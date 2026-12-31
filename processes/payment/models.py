"""
Data models and schemas for Payment Operations.

Defines schemas for:
- Payment Transactions (MFS, Bank, Card, Gateway)
- Daily Channel Collections
- Gateway Settlement Discrepancies
- Reconciliation Summaries
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any


@dataclass
class PaymentTransaction:
    """Represents a single payment transaction record."""
    transaction_id: str
    channel: str  # e.g. 'bKash', 'Nagad', 'Rocket', 'City Bank', 'SSLCommerz'
    channel_type: str  # 'MFS', 'Bank', 'Gateway', 'AutoDebit'
    amount: float
    currency: str = "BDT"
    msisdn: Optional[str] = None
    account_number: Optional[str] = None
    reference: Optional[str] = None
    status: str = "Success"  # 'Success', 'Pending', 'Failed', 'Refunded'
    fee: float = 0.0
    net_amount: float = 0.0
    timestamp: Optional[datetime] = None
    settlement_date: Optional[str] = None
    batch_id: Optional[str] = None
    raw_data: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.net_amount == 0.0 and self.amount > 0:
            self.net_amount = self.amount - self.fee


@dataclass
class ChannelCollectionSummary:
    """Summary of daily collections for a single payment channel."""
    channel: str
    channel_type: str
    transaction_count: int = 0
    gross_amount: float = 0.0
    total_fee: float = 0.0
    net_amount: float = 0.0
    success_count: int = 0
    failed_count: int = 0
    average_ticket_size: float = 0.0


@dataclass
class SettlementDiscrepancy:
    """Discrepancy between internal billing records and external gateway deposits."""
    transaction_id: str
    channel: str
    internal_amount: float
    gateway_amount: float
    discrepancy_amount: float
    discrepancy_type: str  # 'Missing in Gateway', 'Missing in Internal', 'Amount Mismatch', 'Fee Variance'
    notes: str = ""
    resolved: bool = False
