"""
Credit Limit Process Exceptions.
"""


class CreditLimitProcessError(Exception):
    """Base exception for Credit Limit process errors."""
    pass


class OutlookReadError(CreditLimitProcessError):
    """Raised when Outlook email reading fails."""
    pass


class ExtractionError(CreditLimitProcessError):
    """Raised when MSISDN extraction fails."""
    pass


class ExcelExportError(CreditLimitProcessError):
    """Raised when Excel export fails."""
    pass
