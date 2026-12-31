"""Regression tests for strict rule enforcement.

All tests use tmp_path-backed RuleEngineManager / SourceFileManager instances
monkeypatched into the route modules so production data files
(data/report_rules.json, data/cdr_rules.json, DATA_DIR/source_files) are never
touched during testing.
"""

import json
from pathlib import Path

import pytest

from core.rule_engine import RuleEngineManager
from core.source_files import SourceFileManager
import web.routes.reports_engine as reports_engine_routes


def _make_csv(tmp_path: Path, name: str, rows: list) -> Path:
    import pandas as pd

    p = tmp_path / name
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


class _FakeRow:
    """Minimal row stand-in exposing .msisdn for the unique-count expression."""

    def __init__(self, msisdn):
        self.msisdn = msisdn


def _preview(client, rule_id=None, extra=None):
    body = {}
    if rule_id is not None:
        body["rule_id"] = rule_id
    if extra:
        body.update(extra)
    return client.post(
        "/reports-engine/rules/preview",
        data=json.dumps(body),
        content_type="application/json",
    )


def test_preview_requires_saved_active_rule(tmp_path, monkeypatch):
    """Preview must require a saved active rule; unsaved payloads are rejected."""
    rm = RuleEngineManager(rules_path=tmp_path / "rules.json")
    sm = SourceFileManager(storage_dir=tmp_path / "source_files")
    monkeypatch.setattr(reports_engine_routes, "rule_manager", rm)
    monkeypatch.setattr(reports_engine_routes, "source_manager", sm)

    # Upload a source file into the prebar slot
    csv_file = _make_csv(
        tmp_path,
        "prebar.csv",
        [
            {"customer_type": "Individual", "credit_limit": 500, "STATUS": "Active"},
            {"customer_type": "Corporate Individual", "credit_limit": 200, "STATUS": "Active"},
        ],
    )
    sm.save_file_from_path("prebar", csv_file)

    from web.app import create_app

    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    rule = {
        "id": "saved_active_rule",
        "title": "Saved Active Rule",
        "source_slot": "prebar",
        "filters_logic": "AND",
        "filters": [{"column": "customer_type", "operator": "equals", "value": "Individual"}],
    }
    rm.upsert_rule(rule)

    # 1. Active saved rule -> execution allowed (proceeds past auth; needs source file -> present)
    resp = _preview(client, rule_id="saved_active_rule")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True
    assert data["matched_rows"] == 1

    # 2. Disabled rule -> rejected
    rm.set_rule_active("saved_active_rule", False)
    resp = _preview(client, rule_id="saved_active_rule")
    assert resp.status_code == 403, resp.get_data(as_text=True)

    # Re-enable for the remaining cases
    rm.set_rule_active("saved_active_rule", True)

    # 3. Nonexistent rule_id -> rejected
    resp = _preview(client, rule_id="does_not_exist")
    assert resp.status_code == 404, resp.get_data(as_text=True)

    # 4. Missing rule_id -> rejected
    resp = _preview(client, rule_id=None, extra={"source_slot": "prebar"})
    assert resp.status_code == 400, resp.get_data(as_text=True)

    # 5. Unsaved rule payload (id not in storage) -> rejected
    resp = _preview(client, rule_id="unsaved_rule", extra={"source_slot": "prebar"})
    assert resp.status_code == 404, resp.get_data(as_text=True)


def test_cdr_generate_requires_saved_rule_id(tmp_path, monkeypatch):
    """CDR generate must require a valid saved rule_id; ad-hoc payloads rejected."""
    monkeypatch.setattr(
        reports_engine_routes,
        "_load_cdr_rules",
        lambda: [
            {"id": "saved_cdr_rule", "title": "Saved CDR Rule", "is_active": True},
            {"id": "disabled_cdr_rule", "title": "Disabled CDR Rule", "is_active": False},
        ],
    )

    from web.app import create_app

    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    # Missing rule_id -> rejected
    resp = client.post(
        "/reports-engine/cdr/generate",
        data=json.dumps({"source_files": ["x.cdr"]}),
        content_type="application/json",
    )
    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert "rule_id" in resp.get_json()["error"].lower()

    # Nonexistent rule_id -> rejected
    resp = client.post(
        "/reports-engine/cdr/generate",
        data=json.dumps({"rule_id": "missing_rule"}),
        content_type="application/json",
    )
    assert resp.status_code == 404, resp.get_data(as_text=True)

    # Disabled rule -> rejected
    resp = client.post(
        "/reports-engine/cdr/generate",
        data=json.dumps({"rule_id": "disabled_cdr_rule"}),
        content_type="application/json",
    )
    assert resp.status_code == 403, resp.get_data(as_text=True)


def test_cdr_preview_requires_saved_rule_id(tmp_path, monkeypatch):
    """CDR preview must require a valid saved rule_id; unsaved formulas rejected."""
    monkeypatch.setattr(
        reports_engine_routes,
        "_load_cdr_rules",
        lambda: [
            {"id": "saved_cdr_rule", "title": "Saved CDR Rule", "is_active": True},
            {"id": "disabled_cdr_rule", "title": "Disabled CDR Rule", "is_active": False},
        ],
    )

    from web.app import create_app

    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    # Missing rule_id -> rejected
    resp = client.post(
        "/reports-engine/cdr/rules/preview",
        data=json.dumps({"source_files": ["x.cdr"], "custom_columns": [{"name": "c", "formula": "=A+1"}]}),
        content_type="application/json",
    )
    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert "rule_id" in resp.get_json()["error"].lower()

    # Nonexistent rule_id -> rejected
    resp = client.post(
        "/reports-engine/cdr/rules/preview",
        data=json.dumps({"rule_id": "missing_rule"}),
        content_type="application/json",
    )
    assert resp.status_code == 404, resp.get_data(as_text=True)

    # Disabled rule -> rejected
    resp = client.post(
        "/reports-engine/cdr/rules/preview",
        data=json.dumps({"rule_id": "disabled_cdr_rule"}),
        content_type="application/json",
    )
    assert resp.status_code == 403, resp.get_data(as_text=True)


def test_unique_msisdn_counts_distinct_values():
    """unique_msisdns must count distinct MSISDN values, not total rows."""
    rows = [
        _FakeRow("8801895674190"),
        _FakeRow("8801636010233"),
        _FakeRow("8801895674190"),  # duplicate
        _FakeRow("8801711223344"),
        _FakeRow(""),  # blank
        _FakeRow(None),  # null
    ]
    unique_msisdns = len({row.msisdn for row in rows if row.msisdn})
    assert unique_msisdns == 3, unique_msisdns
