"""Phase 3 tests: Payment Rules version history, import/export, diff preview, and module split."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from web.app import create_app


@pytest.fixture
def isolated_payment(tmp_path, monkeypatch):
    """Isolate payment rules, history, templates, and processed outputs in tmp_path."""
    from processes.payment import breakdown_processor, payment_database, service
    from processes.payment.payment_database import PaymentDatabaseManager

    payment_dir = tmp_path / "payment"
    templates_dir = payment_dir / "templates"
    processed_dir = payment_dir / "processed"
    db_dir = payment_dir / "database"
    for directory in (templates_dir, processed_dir, db_dir):
        directory.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(payment_database, "PAYMENT_DIR", payment_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_DB_DIR", db_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_TEMPLATES_DIR", templates_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_PROCESSED_DIR", processed_dir)
    monkeypatch.setattr(PaymentDatabaseManager, "DB_FILE_PATH", db_dir / "Payment_Database.xlsx")
    monkeypatch.setattr(PaymentDatabaseManager, "DB_META_FILE", db_dir / "db_metadata.json")
    monkeypatch.setattr(PaymentDatabaseManager, "TEMPLATES_META_FILE", templates_dir / "templates_meta.json")

    monkeypatch.setattr(breakdown_processor, "PAYMENT_TEMPLATES_DIR", templates_dir)
    monkeypatch.setattr(breakdown_processor, "PAYMENT_PROCESSED_DIR", processed_dir)
    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", payment_dir / "payment_rules.json")
    monkeypatch.setattr(breakdown_processor, "PAYMENT_HISTORY_FILE", payment_dir / "history.json")

    monkeypatch.setattr(service, "PAYMENT_DIR", payment_dir)
    monkeypatch.setattr(service, "PAYMENT_SOURCES_DIR", payment_dir / "sources")
    monkeypatch.setattr(service, "PAYMENT_REPORTS_DIR", payment_dir / "reports")
    monkeypatch.setattr(service, "PAYMENT_MANIFEST_FILE", payment_dir / "manifest.json")
    return payment_dir


@pytest.fixture
def client(isolated_payment):
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def _sample_rules():
    return {
        "column_mappings": {
            "msisdn": ["msisdn", "mobile"],
            "amount": ["amount"],
            "account": ["account"],
            "remarks": ["remarks"],
        },
        "msisdn_rules": {"auto_prefix_880": True, "target_length": 13, "prefix": "880"},
        "date_rules": {"date_source": "generation_date", "date_format": "YYYYMMDD"},
        "format_rules": {
            "payment_method_code": "3001",
            "ftr_check_number": "FTR",
            "default_account_type": "Domestic",
        },
        "processing_rules": {"skip_zero_amount": True, "require_valid_msisdn": True, "omit_total_row": True},
        "operation_rules": {
            "FTR": {
                "remarks_formula": '={WIC} & "_BDT" & {AMOUNT}',
                "reason_code_formula": "BDT{AMOUNT}",
                "card_type": "CHECK",
                "check_number": "FTR",
                "column_field_map": {"WIC": "FIXED:WICX", "AMOUNT": "EXPORT_SELECTED"},
            },
            "CHQ": {
                "remarks_formula": '="CHQ" & {CHQ_NO}',
                "reason_code_formula": "BDT{AMOUNT}",
                "card_type": "CHECK",
                "check_number": "{CHQ_NO}",
                "column_field_map": {"CHQ_NO": "DB:CHQ_NO"},
            },
        },
        "vlookup_table": {"EBL": "Eastern Bank PLC", "KCP": "Key Corporate"},
        "conditional_rules": [
            {
                "id": "pay_rule_one",
                "title": "Large FTR",
                "description": "Override remarks for large FTR",
                "operation_type": "FTR",
                "is_active": True,
                "filters_logic": "AND",
                "filters": [{"column": "AMOUNT", "operator": "greater_than", "value": "1000"}],
                "actions": {"remarks_formula": "={WIC} & \"_BIG\""},
            }
        ],
    }


def test_rules_history_helpers_snapshot_diff_and_bundle(tmp_path, monkeypatch):
    """Direct helper checks: deterministic diff, snapshot persistence/dedupe, import/export bundles."""
    from processes.payment import breakdown_processor
    from processes.payment.rules_history import (
        EXPORT_FORMAT,
        HISTORY_LIMIT,
        build_export_bundle,
        delete_rules_version,
        diff_rules,
        extract_import_bundle,
        get_rules_version,
        list_rules_versions,
        record_rules_version,
        rules_fingerprint,
        summarize_rules,
    )

    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", tmp_path / "payment_rules.json")
    base = _sample_rules()
    target = json.loads(json.dumps(base))
    target["operation_rules"]["FTR"]["remarks_formula"] = "={WIC} & \"_NEW\""
    target["operation_rules"]["FTR"]["column_field_map"]["AMOUNT"] = "FIXED:999"
    target["operation_rules"]["FTR"]["column_field_map"]["NEW_COL"] = "DB:WIC"
    target["operation_rules"]["CASH"] = {"card_type": "CASH"}
    target["operation_rules"].pop("CHQ")
    target["conditional_rules"][0]["is_active"] = False
    target["conditional_rules"].append({"id": "pay_rule_two", "title": "Second", "is_active": True, "actions": {}})

    assert rules_fingerprint(base) == rules_fingerprint(json.loads(json.dumps(base)))
    assert rules_fingerprint(base) != rules_fingerprint(target)
    stats = summarize_rules(base)
    assert stats["operations"] == 2
    assert stats["mapped_columns"] == 3
    assert stats["conditional_rules"] == 1
    assert stats["active_conditional_rules"] == 1
    assert stats["vlookup_rows"] == 2

    diff = diff_rules(base, target)
    assert diff["has_changes"] is True
    assert diff["summary"] == {"added": 5, "removed": 5, "changed": 3, "total": 13}
    kinds_by_path = {item["path"]: item["kind"] for item in diff["changes"]}
    assert kinds_by_path["operation_rules.FTR.remarks_formula"] == "changed"
    assert kinds_by_path["operation_rules.FTR.column_field_map.AMOUNT"] == "changed"
    assert kinds_by_path["operation_rules.FTR.column_field_map.NEW_COL"] == "added"
    assert kinds_by_path["operation_rules.CASH.card_type"] == "added"
    assert kinds_by_path["operation_rules.CHQ.card_type"] == "removed"
    assert kinds_by_path["conditional_rules.pay_rule_one.is_active"] == "changed"
    assert kinds_by_path["conditional_rules.pay_rule_two.title"] == "added"
    assert [group["key"] for group in diff["groups"]] == ["operation_rules", "conditional_rules"]
    assert diff_rules(base, target) == diff

    # History snapshots live beside the active rules file and dedupe identical saves.
    first = record_rules_version(base, action="save", source="test")
    assert first and first["action"] == "save"
    duplicate = record_rules_version(base, action="save", source="test")
    assert duplicate["deduplicated"] is True
    assert len(list_rules_versions()) == 1

    second = record_rules_version(target, action="import", source="test")
    assert second["id"] != first["id"]
    versions = list_rules_versions()
    assert [item["id"] for item in versions] == [second["id"], first["id"]]
    snapshot = get_rules_version(first["id"])
    assert snapshot["rules"]["operation_rules"]["FTR"]["column_field_map"] == {
        "WIC": "FIXED:WICX",
        "AMOUNT": "EXPORT_SELECTED",
    }
    assert (tmp_path / "payment_rules_history" / f"{first['id']}.json").exists()

    bundle = build_export_bundle(target)
    assert bundle["format"] == EXPORT_FORMAT
    assert bundle["schema_version"] == 1
    assert bundle["fingerprint"] == rules_fingerprint(target)
    assert bundle["rules"] == target
    extracted, meta = extract_import_bundle(bundle)
    assert extracted == target
    assert meta["format"] == EXPORT_FORMAT
    assert meta["fingerprint"] == rules_fingerprint(target)

    # Raw rules and double-wrapped payloads are also accepted; bad shapes are rejected.
    raw_rules, raw_meta = extract_import_bundle({"payload": base})
    assert raw_rules == base
    assert raw_meta["format"] == "raw-rules"
    with pytest.raises(ValueError):
        extract_import_bundle({})
    with pytest.raises(ValueError):
        extract_import_bundle({"operation_rules": []})
    with pytest.raises(ValueError):
        extract_import_bundle({"operation_rules": {}, "column_mappings": "bad"})
    with pytest.raises(ValueError):
        extract_import_bundle({"operation_rules": {}, "conditional_rules": "bad"})

    assert delete_rules_version(first["id"]) is True
    assert delete_rules_version(first["id"]) is False
    assert [item["id"] for item in list_rules_versions()] == [second["id"]]

    # Only the newest HISTORY_LIMIT snapshots are kept; older files are pruned.
    pruned_ids = []
    for idx in range(55):
        variant = _sample_rules()
        variant["vlookup_table"]["ROW"] = f"Value {idx}"
        meta = record_rules_version(variant, action="save", source="test")
        assert meta and not meta.get("deduplicated")
        pruned_ids.append(meta["id"])
    history_dir = tmp_path / "payment_rules_history"
    kept = list_rules_versions()
    assert len(kept) == HISTORY_LIMIT == 50
    assert [item["id"] for item in kept] == list(reversed(pruned_ids[-50:]))
    assert not (history_dir / f"{second['id']}.json").exists()
    assert not (history_dir / f"{pruned_ids[0]}.json").exists()
    assert (history_dir / f"{pruned_ids[-50]}.json").exists()


def test_save_persists_even_when_history_recording_fails(isolated_payment, monkeypatch):
    """Version history must never block or roll back saving live rules."""
    from processes.payment import rules_history
    from processes.payment.service import PaymentService

    def fail_history(*args, **kwargs):
        raise RuntimeError("history storage unavailable")

    monkeypatch.setattr(rules_history, "record_rules_version", fail_history)
    service = PaymentService()
    rules = _sample_rules()

    saved = service.save_payment_rules(rules, action="save", summary="Resilience check")

    assert saved == rules
    assert (isolated_payment / "payment_rules.json").exists()
    assert service.get_payment_rules() == rules
    assert not (isolated_payment / "payment_rules_history" / "index.json").exists()


def test_payment_rules_history_api_import_export_diff_and_restore(client, isolated_payment):
    """End-to-end API lifecycle for version history, export, import preview/apply, diff, restore."""
    setup = _sample_rules()
    save_v1 = client.post("/payment/api/rules/save", json={"rules": setup})
    assert save_v1.status_code == 200
    assert save_v1.get_json()["success"] is True

    versions = client.get("/payment/api/rules/versions").get_json()
    assert versions["success"] is True
    assert versions["count"] == len(versions["versions"])
    latest = versions["versions"][0]
    assert latest["action"] == "save"
    assert latest["is_current"] is True
    v1_id = latest["id"]
    initial_reset_id = versions["versions"][-1]["id"]

    assert client.get(f"/payment/api/rules/versions/{v1_id}").get_json()["version"]["rules"] == setup

    # Save a second version with a formula + conditional-rule change.
    v2_rules = json.loads(json.dumps(setup))
    v2_rules["operation_rules"]["FTR"]["remarks_formula"] = '={WIC} & "_V2"'
    v2_rules["conditional_rules"][0]["is_active"] = False
    save_v2 = client.post("/payment/api/rules/save", json={"rules": v2_rules})
    assert save_v2.get_json()["success"] is True
    v2_versions = client.get("/payment/api/rules/versions").get_json()["versions"]
    v2_id = v2_versions[0]["id"]
    assert v2_versions[0]["is_current"] is True
    assert not next(item for item in v2_versions if item["id"] == v1_id)["is_current"]

    diff_v1 = client.get(f"/payment/api/rules/versions/{v1_id}/diff").get_json()
    assert diff_v1["success"] is True
    assert diff_v1["has_changes"] is True
    assert diff_v1["diff"]["summary"]["total"] == 2
    assert diff_v1["left_label"] == "Current rules"

    current_diff = client.get(f"/payment/api/rules/versions/{v2_id}/diff").get_json()
    assert current_diff["has_changes"] is False

    # Export returns a downloadable portable bundle.
    export_resp = client.get("/payment/api/rules/export")
    assert export_resp.status_code == 200
    assert "application/json" in export_resp.headers["Content-Type"]
    assert "attachment; filename=\"payment_rules_export_" in export_resp.headers["Content-Disposition"]
    bundle = json.loads(export_resp.get_data(as_text=True))
    assert bundle["format"] == "payment-rules-bundle"
    assert bundle["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_V2"'

    # Diff endpoint supports bundles, version ids, and explicit left/right rules.
    modified = json.loads(json.dumps(bundle))
    modified["rules"]["operation_rules"]["FTR"]["remarks_formula"] = '={WIC} & "_IMPORTED"'
    modified["rules"]["conditional_rules"] = []
    bundle_diff = client.post("/payment/api/rules/diff", json={"bundle": modified}).get_json()
    assert bundle_diff["success"] is True
    assert bundle_diff["has_changes"] is True
    assert {item["kind"] for item in bundle_diff["diff"]["changes"]} == {"changed", "removed"}
    version_diff = client.post("/payment/api/rules/diff", json={"left_version_id": v2_id, "right_version_id": v1_id}).get_json()
    assert version_diff["success"] is True
    assert version_diff["diff"]["summary"]["total"] == 2
    left_right_diff = client.post("/payment/api/rules/diff", json={"left": setup, "right": v2_rules}).get_json()
    assert left_right_diff["has_changes"] is True
    assert left_right_diff["left_label"] == "Left rules"

    # Dry-run import previews changes without touching saved rules or history.
    history_before_import = client.get("/payment/api/rules/versions").get_json()["count"]
    preview = client.post("/payment/api/rules/import", json={"bundle": modified, "dry_run": True}).get_json()
    assert preview["success"] is True
    assert preview["imported"] is False
    assert preview["changed"] is True
    assert preview["diff"]["has_changes"] is True
    assert client.get("/payment/api/rules").get_json()["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_V2"'
    assert client.get("/payment/api/rules/versions").get_json()["count"] == history_before_import

    # Upload import applies bundle to disk and records an "import" history snapshot.
    upload_payload = io.BytesIO(json.dumps(modified).encode("utf-8"))
    import_resp = client.post(
        "/payment/api/rules/import",
        data={"file": (upload_payload, "payment_rules_import.json"), "dry_run": "false"},
        content_type="multipart/form-data",
    )
    import_data = import_resp.get_json()
    assert import_resp.status_code == 200, import_data
    assert import_data["success"] is True
    assert import_data["imported"] is True
    assert import_data["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_IMPORTED"'
    assert import_data["rules"]["conditional_rules"] == []
    after_import = client.get("/payment/api/rules").get_json()["rules"]
    assert after_import["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_IMPORTED"'
    import_versions = client.get("/payment/api/rules/versions").get_json()["versions"]
    assert import_versions[0]["action"] == "import"
    assert import_versions[0]["is_current"] is True

    # Restore the earlier v1 snapshot; it records a new "restore" snapshot.
    restore_resp = client.post(f"/payment/api/rules/versions/{v1_id}/restore")
    restore_data = restore_resp.get_json()
    assert restore_resp.status_code == 200
    assert restore_data["success"] is True
    assert restore_data["restored_from"] == v1_id
    assert restore_data["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_BDT" & {AMOUNT}'
    assert restore_data["rules"]["conditional_rules"][0]["is_active"] is True
    after_restore = client.get("/payment/api/rules").get_json()["rules"]
    assert after_restore["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_BDT" & {AMOUNT}'
    restored_versions = client.get("/payment/api/rules/versions").get_json()["versions"]
    assert restored_versions[0]["action"] == "restore"
    assert restored_versions[0]["is_current"] is True

    # Existing formula evaluation contract continues to work on restored rules.
    eval_resp = client.post(
        "/payment/api/rules/evaluate",
        json={"formula": '=CONCAT({WIC}, "-", {AMOUNT})', "context": {"WIC": "KCP", "AMOUNT": "50"}},
    ).get_json()
    assert eval_resp["success"] is True
    assert eval_resp["result"] == "KCP-50"

    # Delete a snapshot, and verify 404/400 validation paths.
    delete_resp = client.post(f"/payment/api/rules/versions/{v2_id}/delete").get_json()
    assert delete_resp["success"] is True
    assert delete_resp["deleted"] == v2_id
    assert client.get(f"/payment/api/rules/versions/{v2_id}").status_code == 404
    assert client.get(f"/payment/api/rules/versions/{v2_id}/diff").status_code == 404
    assert client.post(f"/payment/api/rules/versions/{v2_id}/restore").status_code == 404
    assert client.post(f"/payment/api/rules/versions/{v2_id}/delete").status_code == 404
    assert client.post("/payment/api/rules/diff", json={}).status_code == 400
    assert client.post("/payment/api/rules/diff", json={"version_id": "missing_1234"}).status_code == 404
    assert client.post("/payment/api/rules/import", json={"dry_run": False}).status_code == 400
    bad_file = io.BytesIO(b"{not-json")
    bad_import = client.post(
        "/payment/api/rules/import",
        data={"file": (bad_file, "broken.json")},
        content_type="multipart/form-data",
    )
    assert bad_import.status_code == 400
    assert bad_import.get_json()["success"] is False

    # Oversized uploads are rejected before parsing (2 MB maximum).
    oversized = client.post(
        "/payment/api/rules/import",
        data={"file": (io.BytesIO(b" " * (2 * 1024 * 1024 + 1)), "too_large.json")},
        content_type="multipart/form-data",
    )
    assert oversized.status_code == 413
    assert oversized.get_json()["success"] is False

    # Partial imports replace only the top-level sections they provide.
    partial_resp = client.post(
        "/payment/api/rules/import",
        json={"rules": {"format_rules": {"payment_method_code": "9999"}}, "dry_run": False},
    )
    partial_data = partial_resp.get_json()
    assert partial_resp.status_code == 200, partial_data
    assert partial_data["success"] is True
    assert partial_data["rules"]["format_rules"] == {"payment_method_code": "9999"}
    assert partial_data["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_BDT" & {AMOUNT}'
    assert partial_data["rules"]["conditional_rules"][0]["id"] == "pay_rule_one"
    assert partial_data["rules"]["vlookup_table"] == setup["vlookup_table"]
    persisted_partial = client.get("/payment/api/rules").get_json()["rules"]
    assert persisted_partial["format_rules"] == {"payment_method_code": "9999"}
    assert persisted_partial["operation_rules"] == setup["operation_rules"]

    # Reset endpoint restores factory defaults and records a reset snapshot.
    reset_resp = client.post("/payment/api/rules/reset")
    reset_data = reset_resp.get_json()
    assert reset_resp.status_code == 200
    assert reset_data["success"] is True
    assert reset_data["rules"]["operation_rules"]["FTR"]["remarks_formula"] == '={WIC} & "_BDT" & {AMOUNT}'
    assert reset_data["rules"]["format_rules"]["payment_method_code"] == "3001"
    reset_versions = client.get("/payment/api/rules/versions").get_json()
    assert reset_versions["limit"] == 50
    assert reset_versions["versions"][0]["action"] == "reset"
    assert reset_versions["versions"][0]["is_current"] is True

    # History storage stayed beside the isolated rules file.
    history_dir = isolated_payment / "payment_rules_history"
    assert (history_dir / "index.json").exists()
    assert initial_reset_id  # snapshot id is usable metadata


def test_payment_rules_phase3_template_and_module_split(client, isolated_payment):
    """Rules Studio exposes history/import/export UI; JS/CSS are split into scoped modules."""
    root = Path(__file__).resolve().parent.parent
    static = root / "web" / "static"
    templates = root / "web" / "templates" / "payment"

    html = client.get("/payment/rules").get_data(as_text=True)
    html = html.replace("&amp;", "&")
    assert html.count('/static/css/rules_studio_legacy.css') == 1
    assert html.count('/static/css/rules_studio.css') == 1
    assert html.count('/static/css/rules_studio_history.css') == 1
    assert html.index("rules_studio_legacy.css") < html.index("rules_studio.css") < html.index("rules_studio_history.css")
    assert html.index("js/payment_shared.js") < html.index("js/payment_rules_history.js") < html.index("js/payment_dashboard.js")
    assert "js/payment_dashboard_update.js" not in html

    for marker in (
        'id="btnRulesVersionHistory"',
        'onclick="openRulesVersionHistory()"',
        'id="rulesVersionCount"',
        'id="btnRulesImport"',
        'onclick="triggerRulesImport()"',
        'id="rulesImportFileInput"',
        'onchange="handleRulesImportFile(this)"',
        'id="btnRulesExport"',
        'onclick="exportPaymentRules()"',
        'id="rulesVersionHistoryModal"',
        'id="rulesVersionHistoryList"',
        'id="btnRefreshRulesVersions"',
        'onclick="loadRulesVersionHistory()"',
        'id="rulesVersionModalCount"',
        'id="rulesDiffModal"',
        'id="rulesDiffModalTitle"',
        'id="rulesDiffModalSubtitle"',
        'id="rulesDiffSummary"',
        'id="rulesDiffBody"',
        'id="rulesDiffFootnote"',
        'id="rulesDiffApplyBtn"',
        'id="rulesDiffApplyLabel"',
        'onclick="applyRulesDiffAction()"',
        "Version History",
        "Import",
        "Export",
        'onclick="resetPaymentRules()"',
        "Reset All",
        "Exports always use the last saved rules.",
    ):
        assert marker in html, marker

    # Every previously removed legacy hook stays absent.
    for absent in (
        "excelFormulaBar",
        "excelFormulaToolbar",
        "activeFormulaTarget",
        "colMapOpBadge",
        "previewOpBadge",
        "activeOpLabel",
        "sheetTab3",
        "Advanced formula tools",
        "Recent Processed Batches",
    ):
        assert absent not in html, absent

    shared_js = (static / "js" / "payment_shared.js").read_text(encoding="utf-8")
    update_js = (static / "js" / "payment_dashboard_update.js").read_text(encoding="utf-8")
    history_js = (static / "js" / "payment_rules_history.js").read_text(encoding="utf-8")
    studio_js = (static / "js" / "payment_dashboard.js").read_text(encoding="utf-8")

    assert "function escapeHtml" in shared_js
    assert "window.escapeHtml = escapeHtml" in shared_js
    # Payment Update/Database controller retains update hooks outside Rules Studio.
    for marker in (
        "function resetBreakdownModalState",
        "resetBreakdownModalState();",
        "selectedExportPaymentColumn",
        "payment_column: selectedExportPaymentColumn",
        "Continue export",
        "function executeGenerationDirect",
        "function performAmountSearch",
    ):
        assert marker in update_js, marker

    # Compatibility strings retained in legacy payment_dashboard.js name for older assertions.
    for marker in (
        "function escapeHtml",
        "function resetBreakdownModalState",
        "Continue export",
        "payment_column: selectedExportPaymentColumn",
        "selectedExportPaymentColumn",
    ):
        assert marker in studio_js, marker

    for marker in (
        "function openRulesVersionHistory",
        "function loadRulesVersionHistory",
        "function previewRulesVersion",
        "function restoreRulesVersion",
        "function deleteRulesVersion",
        "function exportPaymentRules",
        "function triggerRulesImport",
        "function handleRulesImportFile",
        "function applyRulesDiffAction",
        "function renderRulesDiff",
        "/payment/api/rules/versions",
        "/payment/api/rules/import",
        "/payment/api/rules/export",
        "Preview changes",
        "Restore this version",
        "Import & apply",
        "No differences found",
        "window.openRulesVersionHistory = openRulesVersionHistory",
    ):
        assert marker in history_js, marker

    # Update/Database templates load the split shared + update modules, not Rules Studio.
    for template_name in ("payment_dashboard.html", "database.html"):
        tpl = (templates / template_name).read_text(encoding="utf-8")
        assert "js/payment_shared.js" in tpl
        assert "js/payment_dashboard_update.js" in tpl
        assert "js/payment_dashboard.js" not in tpl

    # CSS split: legacy rules first, scoped core tokens, scoped history/diff styles.
    legacy_css = (static / "css" / "rules_studio_legacy.css").read_text(encoding="utf-8")
    core_css = (static / "css" / "rules_studio.css").read_text(encoding="utf-8")
    history_css = (static / "css" / "rules_studio_history.css").read_text(encoding="utf-8")
    assert ".studio-header" in legacy_css
    assert ".studio-header" not in core_css
    assert ".payment-rules-scope {" in core_css and "--rs-font:" in core_css
    assert ".payment-rules-scope .rules-sticky-bar" in core_css
    assert ".payment-rules-scope .rs-version-card" in history_css
    assert ".payment-rules-scope .rs-diff-row" in history_css
    assert ".payment-rules-scope .rs-diff-stat.is-added" in history_css
    for css in (legacy_css, core_css, history_css):
        assert css.count("{") == css.count("}")

    # Optional tree-sitter JS parse check across the split modules.
    try:
        from tree_sitter import Language, Parser
        import tree_sitter_javascript as tsjs
    except Exception:
        pytest.skip("tree-sitter JavaScript parser not installed")
    parser = Parser(Language(tsjs.language()))
    top_level_names = {}
    for filename, source in (
        ("shared", shared_js),
        ("history", history_js),
        ("studio", studio_js),
        ("update", update_js),
    ):
        tree = parser.parse(source.encode("utf-8"))
        assert tree.root_node.has_error is False, filename
        names = {}
        for node in tree.root_node.children:
            if node.type in ("lexical_declaration", "variable_declaration"):
                for child in node.children:
                    if child.type == "variable_declarator":
                        name_node = child.child_by_field_name("name")
                        if name_node:
                            names[name_node.text.decode()] = filename
            elif node.type == "function_declaration":
                name_node = node.child_by_field_name("name")
                if name_node:
                    names[name_node.text.decode()] = filename
        top_level_names[filename] = names
    assert not (set(top_level_names["studio"]) & set(top_level_names["update"]))
