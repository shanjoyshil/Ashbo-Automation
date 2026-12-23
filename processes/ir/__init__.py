"""
International Roaming (IR) Operations Process Domain.

Contains all business logic, data models, and processing pipelines
for the International Roaming team:
- credit_limit: Outlook email scraping, 880 MSISDN extraction, credit limit automation.
- ir_evening: Daily evening Outlook email chain analysis (prepaid, postpaid, card update).
- ir_unbill: Subscriber database consolidation (Robi, Airtel, Auto Debit) and daily unbill deductions.
"""

from processes.credit_limit.service import CreditLimitService
from processes.ir_evening.service import IREveningService
from processes.ir_unbill.service import IRUnbillService

__all__ = [
    "CreditLimitService",
    "IREveningService",
    "IRUnbillService",
]
