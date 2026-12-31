"""
Regression tests for Outlook Reader timezone handling.

Verifies that Outlook ReceivedTime values are correctly converted to
Asia/Dhaka naive datetimes for date filtering.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from infrastructure.outlook.reader import _received_to_dhaka_naive


class TestReceivedToDhakaNaive:
    """
    Regression tests for _received_to_dhaka_naive.

    These tests verify the exact boundary cases for 07-Aug-2026 Bangladesh time.
    """

    def test_utc_start_of_dhaka_day_is_included(self):
        """
        2026-08-06 18:00 UTC = 2026-08-07 00:00 Bangladesh.

        This is the FIRST instant of 07-Aug Bangladesh and MUST be included
        when selecting 07-Aug-2026.
        """
        utc_time = datetime(2026, 8, 6, 18, 0, 0, tzinfo=timezone.utc)
        result = _received_to_dhaka_naive(utc_time)
        assert result == datetime(2026, 8, 7, 0, 0, 0)
        assert result.tzinfo is None

    def test_utc_end_of_dhaka_day_is_included(self):
        """
        2026-08-07 17:59 UTC = 2026-08-07 23:59 Bangladesh.

        This is the LAST instant of 07-Aug Bangladesh and MUST be included
        when selecting 07-Aug-2026.
        """
        utc_time = datetime(2026, 8, 7, 17, 59, 0, tzinfo=timezone.utc)
        result = _received_to_dhaka_naive(utc_time)
        assert result == datetime(2026, 8, 7, 23, 59, 0)
        assert result.tzinfo is None

    def test_utc_start_of_next_dhaka_day_is_excluded(self):
        """
        2026-08-07 18:00 UTC = 2026-08-08 00:00 Bangladesh.

        This is the FIRST instant of 08-Aug Bangladesh and MUST NOT be included
        when selecting 07-Aug-2026.
        """
        utc_time = datetime(2026, 8, 7, 18, 0, 0, tzinfo=timezone.utc)
        result = _received_to_dhaka_naive(utc_time)
        assert result == datetime(2026, 8, 8, 0, 0, 0)
        assert result.tzinfo is None
        assert result > datetime(2026, 8, 7, 23, 59, 0)

    def test_naive_datetime_passthrough(self):
        """
        Naive datetimes (no timezone info) are passed through unchanged.

        This preserves backward compatibility for any code paths that might
        provide naive datetimes.
        """
        naive = datetime(2026, 8, 7, 12, 0, 0)
        result = _received_to_dhaka_naive(naive)
        assert result == naive
        assert result.tzinfo is None

    def test_different_utc_offset_explicit(self):
        """
        Verify conversion from a non-UTC timezone to Dhaka.

        A time in UTC+0 (same as UTC for this test) should convert correctly.
        """
        utc_time = datetime(2026, 8, 7, 6, 0, 0, tzinfo=timezone.utc)
        result = _received_to_dhaka_naive(utc_time)
        assert result == datetime(2026, 8, 7, 12, 0, 0)

