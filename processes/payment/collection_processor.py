"""
Payment Collection Processor.

Parses, normalizes, and aggregates collection feeds from various financial channels:
- MFS: bKash, Nagad, Upay, Rocket
- Bank Direct Feeds: City Bank, BRAC Bank, Eastern Bank (EBL), Dutch-Bangla Bank (DBBL)
- Payment Gateway Reports: SSLCommerz, PortWallet, Shurjopay
"""

import re
import logging
from typing import List, Dict, Any, Optional
import pandas as pd
from processes.payment.models import PaymentTransaction, ChannelCollectionSummary

logger = logging.getLogger(__name__)


def normalize_amount(val: Any) -> float:
    """Parse numeric currency amount from diverse string formats."""
    if val is None or pd.isna(val):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("BDT", "").replace("Tk", "").replace("$", "")
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def normalize_msisdn(val: Any) -> str:
    """Normalize Bangladeshi phone number to 880 prefix standard (8801XXXXXXXXX)."""
    if val is None or pd.isna(val):
        return ""
    val_str = str(val).strip()
    if not val_str or val_str.lower() in ("nan", "none", "null"):
        return ""

    # Strip trailing float decimal '.0' (common when pandas reads numeric phone columns)
    if val_str.endswith(".0"):
        val_str = val_str[:-2]
    elif "." in val_str and not val_str.startswith("0."):
        try:
            f = float(val_str)
            if f.is_integer():
                val_str = str(int(f))
        except (ValueError, OverflowError):
            pass

    digits = re.sub(r"\D", "", val_str)
    if not digits:
        return ""

    # Standardize to 8801XXXXXXXXX (13 digits)
    if len(digits) == 13 and digits.startswith("8801"):
        return digits
    if len(digits) == 12 and digits.startswith("881"):
        return "880" + digits[2:]
    if len(digits) == 11 and digits.startswith("01"):
        return "88" + digits
    if len(digits) == 10 and digits.startswith("1"):
        return "880" + digits
    return digits


class CollectionProcessor:
    """Extracts and consolidates payment collections from uploaded channel files."""

    CHANNEL_COLUMN_ALIASES = {
        "transaction_id": ["trxid", "trx id", "transaction id", "trans_id", "reference_no", "voucher no", "txnid"],
        "amount": ["amount", "paid amount", "collected amount", "trans_amount", "gross_amount", "credit"],
        "msisdn": ["msisdn", "mobile", "phone", "subscriber", "customer mobile", "sender_no"],
        "fee": ["fee", "charge", "commission", "service_charge", "mdr_charge", "vat"],
        "status": ["status", "txn_status", "result", "payment status", "state"],
    }

    @classmethod
    def _find_column(cls, df: pd.DataFrame, target_field: str) -> Optional[str]:
        cols = {str(c).lower().strip(): c for c in df.columns}
        for alias in cls.CHANNEL_COLUMN_ALIASES.get(target_field, []):
            if alias in cols:
                return cols[alias]
        return None

    def process_dataframe(self, df: pd.DataFrame, channel_name: str, channel_type: str = "MFS") -> List[PaymentTransaction]:
        """Convert a generic channel DataFrame into structured PaymentTransaction objects."""
        if df is None or df.empty:
            return []

        col_txid = self._find_column(df, "transaction_id")
        col_amt = self._find_column(df, "amount")
        col_msisdn = self._find_column(df, "msisdn")
        col_fee = self._find_column(df, "fee")
        col_status = self._find_column(df, "status")

        transactions: List[PaymentTransaction] = []
        for idx, row in df.iterrows():
            amt = normalize_amount(row[col_amt]) if col_amt else 0.0
            if amt <= 0.0:
                continue

            txid = str(row[col_txid]).strip() if col_txid and pd.notna(row[col_txid]) else f"TXN-{idx+1:06d}"
            msisdn_val = normalize_msisdn(row[col_msisdn]) if col_msisdn else ""
            fee_val = normalize_amount(row[col_fee]) if col_fee else 0.0
            status_val = str(row[col_status]).strip() if col_status and pd.notna(row[col_status]) else "Success"

            transactions.append(
                PaymentTransaction(
                    transaction_id=txid,
                    channel=channel_name,
                    channel_type=channel_type,
                    amount=amt,
                    fee=fee_val,
                    net_amount=amt - fee_val,
                    msisdn=msisdn_val,
                    status=status_val,
                )
            )

        return transactions

    def aggregate_channel_summary(self, transactions: List[PaymentTransaction], channel_name: str, channel_type: str) -> ChannelCollectionSummary:
        """Calculate aggregate performance metrics for a specific channel."""
        ch_txns = [t for t in transactions if t.channel == channel_name]
        count = len(ch_txns)
        if count == 0:
            return ChannelCollectionSummary(channel=channel_name, channel_type=channel_type)

        gross = sum(t.amount for t in ch_txns)
        fee = sum(t.fee for t in ch_txns)
        net = sum(t.net_amount for t in ch_txns)
        success = sum(1 for t in ch_txns if str(t.status).lower() in ("success", "completed", "approved", "successful"))
        failed = count - success
        avg_ticket = gross / count if count > 0 else 0.0

        return ChannelCollectionSummary(
            channel=channel_name,
            channel_type=channel_type,
            transaction_count=count,
            gross_amount=round(gross, 2),
            total_fee=round(fee, 2),
            net_amount=round(net, 2),
            success_count=success,
            failed_count=failed,
            average_ticket_size=round(avg_ticket, 2),
        )
