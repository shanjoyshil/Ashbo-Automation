"""Optional Playwright E2E coverage for Payment Rules Studio Phase 3 UI.

Skips automatically when Playwright or a local Chromium-based browser is not
available (for example in the minimal CI environment).
"""

from __future__ import annotations

import json
import threading

import pytest

from web.app import create_app


@pytest.fixture
def live_payment_server(tmp_path, monkeypatch):
    """Run the Flask app on an ephemeral localhost port with isolated payment storage."""
    from processes.payment import breakdown_processor, payment_database, service
    from processes.payment.payment_database import PaymentDatabaseManager
    from werkzeug.serving import make_server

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

    app = create_app()
    app.config["TESTING"] = True
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", payment_dir
    finally:
        server.shutdown()
        thread.join(timeout=5)


def _launch_chromium(playwright):
    attempts = (
        {"channel": "chrome"},
        {"channel": "msedge"},
        {},
    )
    for kwargs in attempts:
        try:
            return playwright.chromium.launch(headless=True, **kwargs)
        except Exception:
            continue
    return None


def test_rules_studio_history_export_import_diff_e2e(live_payment_server, tmp_path):
    """Exercise Rules Studio save -> history -> diff preview -> restore -> export -> import."""
    sync_api = pytest.importorskip("playwright.sync_api")
    base_url, _payment_dir = live_payment_server

    with sync_api.sync_playwright() as playwright:
        browser = _launch_chromium(playwright)
        if browser is None:
            pytest.skip("No local Chromium/Chrome/Edge browser available for Playwright E2E")
        try:
            page = browser.new_page(accept_downloads=True)
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"{base_url}/payment/rules", wait_until="domcontentloaded")
            page.wait_for_selector("#rulesStickyBar")
            page.wait_for_function(
                "() => document.getElementById('opRemarksFormula')"
                " && document.getElementById('opRemarksFormula').value.length > 0"
            )
            page.wait_for_function("() => parseInt(document.getElementById('rulesVersionCount').textContent, 10) >= 1")

            # Edit an operation formula and save; version count should increment.
            page.locator("#operationFormulaSection summary").click()
            page.locator("#opRemarksFormula").fill('={WIC} & "_E2E"')
            page.wait_for_function("() => !document.getElementById('btnSavePaymentRules').disabled")
            with page.expect_response(
                lambda response: response.url.endswith("/payment/api/rules/save")
                and response.request.method == "POST"
            ) as save_response:
                page.click("#btnSavePaymentRules")
            assert save_response.value.json()["success"] is True
            page.wait_for_function("() => document.getElementById('btnSavePaymentRules').disabled")
            page.wait_for_function("() => parseInt(document.getElementById('rulesVersionCount').textContent, 10) >= 2")

            # Open Version History: newest card is the current saved version.
            page.click("#btnRulesVersionHistory")
            page.wait_for_selector("#rulesVersionHistoryModal.show")
            page.wait_for_selector("#rulesVersionHistoryList .rs-version-card")
            cards = page.locator("#rulesVersionHistoryList .rs-version-card")
            assert cards.count() >= 2
            sync_api.expect(cards.nth(0).locator(".rs-action-badge.is-save")).to_be_visible()
            sync_api.expect(cards.nth(0).locator(".rs-current-chip")).to_be_visible()

            # Previewing the current snapshot shows "no differences".
            cards.nth(0).locator("button[data-action='preview']").click()
            page.wait_for_selector("#rulesDiffModal.show")
            sync_api.expect(page.locator("#rulesDiffBody")).to_contain_text("No differences found")
            page.locator("#rulesDiffModal .modal-footer button[data-bs-dismiss='modal']").click()
            sync_api.expect(page.locator("#rulesDiffModal")).to_be_hidden()

            # Preview an older snapshot and apply the restore directly from the diff modal.
            cards.nth(1).locator("button[data-action='preview']").click()
            page.wait_for_selector("#rulesDiffModal.show")
            sync_api.expect(page.locator("#rulesDiffBody")).to_contain_text("Remarks formula")
            sync_api.expect(page.locator("#rulesDiffBody")).to_contain_text("_E2E")
            assert page.locator("#rulesDiffBody .rs-diff-row[data-diff-kind='changed']").count() >= 1
            with page.expect_response(
                lambda response: "/payment/api/rules/versions/" in response.url
                and response.url.endswith("/restore")
                and response.request.method == "POST"
            ) as restore_response:
                page.click("#rulesDiffApplyBtn")
            assert restore_response.value.json()["success"] is True
            sync_api.expect(page.locator("#rulesDiffModal")).to_be_hidden()
            page.wait_for_function(
                "() => !document.getElementById('opRemarksFormula').value.includes('_E2E')"
            )
            page.wait_for_function("() => parseInt(document.getElementById('rulesVersionCount').textContent, 10) >= 3")
            page.locator("#rulesVersionHistoryModal .modal-footer button[data-bs-dismiss='modal']").click()
            sync_api.expect(page.locator("#rulesVersionHistoryModal")).to_be_hidden()

            # Export downloads a portable JSON bundle of the last saved rules.
            with page.expect_download() as download_info:
                page.click("#btnRulesExport")
            download = download_info.value
            assert download.suggested_filename.startswith("payment_rules_export_")
            assert download.suggested_filename.endswith(".json")
            export_path = tmp_path / download.suggested_filename
            download.save_as(str(export_path))
            bundle = json.loads(export_path.read_text(encoding="utf-8"))
            assert bundle["format"] == "payment-rules-bundle"
            assert "operation_rules" in bundle["rules"]

            # Import a modified bundle: preview diff, then apply and hydrate the studio.
            modified_bundle = json.loads(json.dumps(bundle))
            modified_bundle["rules"]["operation_rules"]["FTR"]["remarks_formula"] = '={WIC} & "_IMPORTED_E2E"'
            import_path = tmp_path / "modified_rules_bundle.json"
            import_path.write_text(json.dumps(modified_bundle, indent=2), encoding="utf-8")
            page.set_input_files("#rulesImportFileInput", str(import_path))
            page.wait_for_selector("#rulesDiffModal.show")
            sync_api.expect(page.locator("#rulesDiffModalTitle")).to_contain_text("Preview rules import")
            sync_api.expect(page.locator("#rulesDiffBody")).to_contain_text("_IMPORTED_E2E")
            sync_api.expect(page.locator("#rulesDiffBody .rs-diff-row")).to_have_count(1)
            with page.expect_response(
                lambda response: response.url.endswith("/payment/api/rules/import")
                and response.request.method == "POST"
            ) as import_response:
                page.click("#rulesDiffApplyBtn")
            assert import_response.value.json()["success"] is True
            sync_api.expect(page.locator("#rulesDiffModal")).to_be_hidden()
            page.wait_for_function(
                "() => document.getElementById('opRemarksFormula').value.includes('_IMPORTED_E2E')"
            )
            page.wait_for_function("() => parseInt(document.getElementById('rulesVersionCount').textContent, 10) >= 4")
            assert page_errors == []

            # Payment Update / Database pages keep working with their split controller module.
            for path in ("/payment/dashboard", "/payment/database"):
                page.goto(f"{base_url}{path}", wait_until="domcontentloaded")
                page.wait_for_function(
                    "() => typeof selectActiveRecord === 'function'"
                    " && typeof switchMainTab === 'function'"
                    " && typeof resetBreakdownModalState === 'function'"
                )
            assert page_errors == []
        finally:
            browser.close()
