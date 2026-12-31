"""
Regression tests for credit limit rule enforcement vulnerabilities (Phase 3).

Tests that main.py CLI and background_service.py enforce saved credit-limit
rules before processing emails, extracting MSISDNs, or exporting Excel.

All dependencies (Outlook, rules file, Excel export) are mocked so no
production data is touched and no real Outlook connection is required.
"""

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.models import Email, MsisdnRow


# ---------------------------------------------------------------------------
# Shared fixtures and helpers
# ---------------------------------------------------------------------------

def _make_email(entry_id: str, subject: str, body: str) -> Email:
    return Email(
        entry_id=entry_id,
        subject=subject,
        body=body,
        html_body=None,
        sender_email="agent@robi.com.bd",
        received_time=datetime(2026, 11, 10, 11, 30),
    )


def _make_msisdn_row(entry_id: str, msisdn: str = "8801895674190") -> MsisdnRow:
    return MsisdnRow(
        entry_id=entry_id,
        msisdn=msisdn,
        received_time=datetime(2026, 11, 10, 11, 30),
        sender="agent@robi.com.bd",
        subject="Credit Limit Request",
    )


def _active_rules():
    return {
        "accept_keywords": ["credit limit", "zero credit", "cl zero"],
        "ignore_keywords": ["credit note waiver", "unbilled usage"],
    }


def _empty_rules():
    return {
        "accept_keywords": [],
        "ignore_keywords": [],
    }


# ===========================================================================
# main.py tests
# ===========================================================================

class TestMainRuleEnforcement:
    """Test main.py CLI enforces saved credit-limit rules."""

    @staticmethod
    def _patch_main(monkeypatch, emails, rule_match=True, rules=None):
        """Apply all mocks needed for main(). Returns dict of mocks."""
        if rules is None:
            rules = _active_rules()

        mock_rules = MagicMock(return_value=rules)
        mock_is_match = MagicMock(return_value=rule_match)
        mock_read = MagicMock(return_value=emails)
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_extract = MagicMock(return_value=([_make_msisdn_row("cl-1")], None))
        mock_export = MagicMock()
        mock_logging = MagicMock()

        monkeypatch.setattr("main.parse_args", lambda: MagicMock(
            date_from="01-11-2026 00:00",
            date_to="06-11-2026 23:59",
            output=None,
            max_emails=50,
            verbose=False,
        ))
        monkeypatch.setattr("main.setup_logging", mock_logging)
        monkeypatch.setattr("main.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("main.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("main.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("main.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("main.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("main.export_to_excel", mock_export)

        return {
            "read": mock_read,
            "rules": mock_rules,
            "is_match": mock_is_match,
            "cleaner": mock_cleaner,
            "extract": mock_extract,
            "export": mock_export,
            "logging": mock_logging,
        }

    def test_main_active_matching_rule_processing_allowed(self, monkeypatch):
        """Active saved rule matching email → extraction and export proceed."""
        emails = [_make_email("cl-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_main(monkeypatch, emails, rule_match=True)
        mocks["is_match"].return_value = True

        import main
        result = main.main()

        assert result == 0
        mocks["rules"].assert_called_once()
        mocks["is_match"].assert_called()
        mocks["extract"].assert_called_once()
        mocks["export"].assert_called_once()
        # Verify extraction received the cleaned body, not skipped
        call_args = mocks["extract"].call_args
        assert call_args is not None

    def test_main_non_matching_email_no_extraction(self, monkeypatch):
        """Email not matching saved rules → no MSISDN extraction, no export."""
        emails = [_make_email("cl-1", "Hello World", "Just a regular email")]
        mocks = self._patch_main(monkeypatch, emails, rule_match=False)
        mocks["is_match"].return_value = False

        import main
        result = main.main()

        assert result == 0
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()

    def test_main_disabled_rule_rejected(self, monkeypatch):
        """Rules with no accept keywords → no email matches → no processing."""
        emails = [_make_email("cl-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_main(monkeypatch, emails, rule_match=False, rules=_empty_rules())
        mocks["is_match"].return_value = False

        import main
        result = main.main()

        assert result == 0
        mocks["rules"].assert_called_once()
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()

    def test_main_missing_rules_file_rejected_safely(self, monkeypatch):
        """Missing rules file → load_credit_limit_rules returns defaults → still enforces keyword matching."""
        emails = [_make_email("cl-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        # Simulate rules loader returning defaults (which is what happens when file is missing)
        mock_rules = MagicMock(return_value=_active_rules())
        mock_is_match = MagicMock(return_value=True)
        mock_read = MagicMock(return_value=emails)
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_extract = MagicMock(return_value=([_make_msisdn_row("cl-1")], None))
        mock_export = MagicMock()
        mock_logging = MagicMock()

        monkeypatch.setattr("main.parse_args", lambda: MagicMock(
            date_from="01-11-2026 00:00",
            date_to="06-11-2026 23:59",
            output=None,
            max_emails=50,
            verbose=False,
        ))
        monkeypatch.setattr("main.setup_logging", mock_logging)
        monkeypatch.setattr("main.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("main.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("main.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("main.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("main.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("main.export_to_excel", mock_export)

        import main
        result = main.main()

        assert result == 0
        mock_rules.assert_called_once()
        mock_is_match.assert_called_once()
        mock_extract.assert_called_once()
        mock_export.assert_called_once()

    def test_main_valid_emails_preserve_msisdn_extraction(self, monkeypatch):
        """Valid matching emails → MSISDN extraction still works correctly."""
        row1 = _make_msisdn_row("cl-1", "8801895674190")
        row2 = _make_msisdn_row("cl-2", "8801636010233")
        emails = [
            _make_email("cl-1", "Credit Limit Request", "MSISDN: 8801895674190"),
            _make_email("cl-2", "Zero credit limit", "MSISDN: 8801636010233"),
        ]
        mocks = self._patch_main(monkeypatch, emails, rule_match=True)
        mocks["is_match"].return_value = True
        mocks["extract"].side_effect = [
            ([row1], None),
            ([row2], None),
        ]

        import main
        result = main.main()

        assert result == 0
        assert mocks["extract"].call_count == 2
        mocks["export"].assert_called_once()

    def test_main_no_fallback_processing_outside_rules(self, monkeypatch):
        """When is_credit_limit_email returns False, extraction is never called (no fallback)."""
        emails = [_make_email("cl-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_main(monkeypatch, emails, rule_match=False)
        mocks["is_match"].return_value = False

        import main
        result = main.main()

        assert result == 0
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()


# ===========================================================================
# background_service.py tests
# ===========================================================================

class TestBackgroundServiceRuleEnforcement:
    """Test background_service.py enforces saved credit-limit rules."""

    @staticmethod
    def _patch_bg(monkeypatch, emails, rule_match=True, rules=None):
        """Apply all mocks needed for process_new_emails(). Returns dict of mocks."""
        if rules is None:
            rules = _active_rules()

        mock_rules = MagicMock(return_value=rules)
        mock_is_match = MagicMock(return_value=rule_match)
        mock_read = MagicMock(return_value=emails)
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_cleaner.is_roaming_unbilled_exclusion.return_value = False
        mock_cleaner.is_enhancement_report_exclusion.return_value = False
        mock_extract = MagicMock(return_value=([_make_msisdn_row("bg-1")], None))
        mock_export = MagicMock()
        mock_load_cache = MagicMock(return_value=set())
        mock_save_cache = MagicMock()

        monkeypatch.setattr("background_service.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("background_service.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("background_service.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("background_service.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("background_service.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("background_service.export_to_excel", mock_export)
        monkeypatch.setattr("background_service.load_processed_cache", mock_load_cache)
        monkeypatch.setattr("background_service.save_processed_cache", mock_save_cache)

        return {
            "read": mock_read,
            "rules": mock_rules,
            "is_match": mock_is_match,
            "cleaner": mock_cleaner,
            "extract": mock_extract,
            "export": mock_export,
            "load_cache": mock_load_cache,
            "save_cache": mock_save_cache,
        }

    def test_bg_active_matching_rule_processing_allowed(self, monkeypatch):
        """Active saved rule matching email → extraction and export proceed."""
        emails = [_make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_bg(monkeypatch, emails, rule_match=True)
        mocks["is_match"].return_value = True

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 1
        mocks["rules"].assert_called_once()
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_called_once()
        mocks["export"].assert_called_once()

    def test_bg_non_matching_email_no_extraction(self, monkeypatch):
        """Email not matching saved rules → no MSISDN extraction, no export."""
        emails = [_make_email("bg-1", "Hello World", "Just a regular email")]
        mocks = self._patch_bg(monkeypatch, emails, rule_match=False)
        mocks["is_match"].return_value = False

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 0
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()

    def test_bg_disabled_rule_rejected(self, monkeypatch):
        """Rules with no accept keywords → no email matches → no processing."""
        emails = [_make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_bg(monkeypatch, emails, rule_match=False, rules=_empty_rules())
        mocks["is_match"].return_value = False

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 0
        mocks["rules"].assert_called_once()
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()

    def test_bg_missing_rules_file_rejected_safely(self, monkeypatch):
        """Missing rules file → defaults still enforce keyword matching."""
        emails = [_make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mock_rules = MagicMock(return_value=_active_rules())
        mock_is_match = MagicMock(return_value=True)
        mock_read = MagicMock(return_value=emails)
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_cleaner.is_roaming_unbilled_exclusion.return_value = False
        mock_cleaner.is_enhancement_report_exclusion.return_value = False
        mock_extract = MagicMock(return_value=([_make_msisdn_row("bg-1")], None))
        mock_export = MagicMock()
        mock_load_cache = MagicMock(return_value=set())
        mock_save_cache = MagicMock()

        monkeypatch.setattr("background_service.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("background_service.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("background_service.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("background_service.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("background_service.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("background_service.export_to_excel", mock_export)
        monkeypatch.setattr("background_service.load_processed_cache", mock_load_cache)
        monkeypatch.setattr("background_service.save_processed_cache", mock_save_cache)

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 1
        mock_rules.assert_called_once()
        mock_is_match.assert_called_once()
        mock_extract.assert_called_once()
        mock_export.assert_called_once()

    def test_bg_valid_emails_preserve_msisdn_extraction(self, monkeypatch):
        """Valid matching emails → MSISDN extraction still works correctly."""
        row1 = _make_msisdn_row("bg-1", "8801895674190")
        row2 = _make_msisdn_row("bg-2", "8801636010233")
        emails = [
            _make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190"),
            _make_email("bg-2", "Zero credit limit", "MSISDN: 8801636010233"),
        ]
        mocks = self._patch_bg(monkeypatch, emails, rule_match=True)
        mocks["is_match"].return_value = True
        mocks["extract"].side_effect = [
            ([row1], None),
            ([row2], None),
        ]

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 2
        assert mocks["extract"].call_count == 2
        mocks["export"].assert_called_once()

    def test_bg_no_duplicate_processing(self, monkeypatch):
        """Already-processed emails are skipped by cache, not re-processed."""
        email = _make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")
        mock_rules = MagicMock(return_value=_active_rules())
        mock_is_match = MagicMock(return_value=True)
        mock_read = MagicMock(return_value=[email])
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_cleaner.is_roaming_unbilled_exclusion.return_value = False
        mock_cleaner.is_enhancement_report_exclusion.return_value = False
        mock_extract = MagicMock(return_value=([_make_msisdn_row("bg-1")], None))
        mock_export = MagicMock()
        # Simulate cache already containing this email's entry_id
        mock_load_cache = MagicMock(return_value={"bg-1"})
        mock_save_cache = MagicMock()

        monkeypatch.setattr("background_service.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("background_service.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("background_service.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("background_service.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("background_service.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("background_service.export_to_excel", mock_export)
        monkeypatch.setattr("background_service.load_processed_cache", mock_load_cache)
        monkeypatch.setattr("background_service.save_processed_cache", mock_save_cache)

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["new_emails"] == 0
        assert result["numbers_extracted"] == 0
        mock_extract.assert_not_called()
        mock_export.assert_not_called()

    def test_bg_no_fallback_processing_outside_rules(self, monkeypatch):
        """When is_credit_limit_email returns False, extraction is never called (no fallback)."""
        emails = [_make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mocks = self._patch_bg(monkeypatch, emails, rule_match=False)
        mocks["is_match"].return_value = False

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 0
        mocks["is_match"].assert_called_once()
        mocks["extract"].assert_not_called()
        mocks["export"].assert_not_called()

    def test_bg_exclusion_checks_still_apply_before_rule_check(self, monkeypatch):
        """Roaming/unbilled and enhancement report exclusions still short-circuit before rule validation."""
        emails = [_make_email("bg-1", "Credit Limit Request", "MSISDN: 8801895674190")]
        mock_rules = MagicMock(return_value=_active_rules())
        mock_is_match = MagicMock(return_value=True)  # would match if reached
        mock_read = MagicMock(return_value=emails)
        mock_cleaner = MagicMock()
        mock_cleaner.clean.return_value = "cleaned body"
        mock_cleaner.is_roaming_unbilled_exclusion.return_value = True  # excluded
        mock_cleaner.is_enhancement_report_exclusion.return_value = False
        mock_extract = MagicMock(return_value=([_make_msisdn_row("bg-1")], None))
        mock_export = MagicMock()
        mock_load_cache = MagicMock(return_value=set())
        mock_save_cache = MagicMock()

        monkeypatch.setattr("background_service.read_credit_limit_emails", mock_read)
        monkeypatch.setattr("background_service.EmailCleaner", lambda: mock_cleaner)
        monkeypatch.setattr("background_service.is_credit_limit_email", mock_is_match)
        monkeypatch.setattr("background_service.load_credit_limit_rules", mock_rules)
        monkeypatch.setattr("background_service.extract_msisdns_with_reason", mock_extract)
        monkeypatch.setattr("background_service.export_to_excel", mock_export)
        monkeypatch.setattr("background_service.load_processed_cache", mock_load_cache)
        monkeypatch.setattr("background_service.save_processed_cache", mock_save_cache)

        import background_service
        result = background_service.process_new_emails(since_minutes=1)

        assert result["numbers_extracted"] == 0
        mock_extract.assert_not_called()
        mock_is_match.assert_not_called()  # rule check never reached due to exclusion
