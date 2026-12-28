"""
Custom exceptions for the Credit Limit Processing System V1.
"""


class CreditLimitProcessingError(Exception):
    """Base exception for all processing errors."""

    def __init__(self, message: str, details: dict = None) -> None:
        super().__init__(message)
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            return f"{super().__str__()} | Details: {self.details}"
        return super().__str__()


class OutlookConnectionError(CreditLimitProcessingError):
    """Raised when Outlook COM connection fails."""
    pass


class FolderNotFoundError(CreditLimitProcessingError):
    """Raised when the target Outlook folder cannot be found."""
    pass


class EmailReadError(CreditLimitProcessingError):
    """Raised when an individual email cannot be read."""
    pass


class MSISDNValidationError(CreditLimitProcessingError):
    """Raised when an MSISDN fails validation."""
    pass


class ExcelExportError(CreditLimitProcessingError):
    """Raised when Excel export fails."""
    pass


class ConfigurationError(CreditLimitProcessingError):
    """Raised when configuration is invalid or missing."""
    pass
