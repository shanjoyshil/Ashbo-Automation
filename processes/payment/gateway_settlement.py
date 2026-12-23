"""
Payment Gateway Settlement & Reconciliation Engine.

Performs automated two-way matching:
1. Internal Billing / Core Banking Payment Ledger
2. External Payment Gateway Settlement Deposit Feed (SSLCommerz, PortWallet, Bank Gateway)

Detects and flags:
- Matched transactions (exact ID and amount)
- Amount variances / unexpected fee deductions
- Missing transactions on either side (potential chargebacks or drops)
"""

from typing import List, Dict, Any, Tuple
import pandas as pd
from processes.payment.models import PaymentTransaction, SettlementDiscrepancy


class GatewaySettlementEngine:
    """Performs reconciliation between internal billing logs and gateway settlements."""

    def reconcile(
        self,
        internal_txns: List[PaymentTransaction],
        gateway_txns: List[PaymentTransaction],
    ) -> Tuple[List[Dict[str, Any]], List[SettlementDiscrepancy], Dict[str, Any]]:
        """
        Reconcile internal payment records with gateway settlement records.

        Returns:
            matched_records: List of successfully matched transaction details
            discrepancies: List of discrepancy records
            summary_stats: High level metrics (match rate, total matched, variance)
        """
        internal_map = {t.transaction_id.strip(): t for t in internal_txns if t.transaction_id}
        gateway_map = {t.transaction_id.strip(): t for t in gateway_txns if t.transaction_id}

        matched_records: List[Dict[str, Any]] = []
        discrepancies: List[SettlementDiscrepancy] = []

        # 1. Check internal records against gateway
        for txid, int_t in internal_map.items():
            if txid in gateway_map:
                gw_t = gateway_map[txid]
                amt_diff = abs(int_t.amount - gw_t.amount)
                if amt_diff < 0.01:
                    matched_records.append({
                        "transaction_id": txid,
                        "channel": gw_t.channel or int_t.channel,
                        "amount": int_t.amount,
                        "fee": gw_t.fee,
                        "net_settled": gw_t.net_amount,
                        "status": "Matched",
                    })
                else:
                    discrepancies.append(
                        SettlementDiscrepancy(
                            transaction_id=txid,
                            channel=gw_t.channel,
                            internal_amount=int_t.amount,
                            gateway_amount=gw_t.amount,
                            discrepancy_amount=gw_t.amount - int_t.amount,
                            discrepancy_type="Amount Mismatch",
                            notes=f"Internal: {int_t.amount:.2f}, Gateway: {gw_t.amount:.2f}",
                        )
                    )
            else:
                discrepancies.append(
                    SettlementDiscrepancy(
                        transaction_id=txid,
                        channel=int_t.channel,
                        internal_amount=int_t.amount,
                        gateway_amount=0.0,
                        discrepancy_amount=-int_t.amount,
                        discrepancy_type="Missing in Gateway",
                        notes="Recorded in internal ledger but missing in gateway deposit.",
                    )
                )

        # 2. Check gateway records missing in internal
        for txid, gw_t in gateway_map.items():
            if txid not in internal_map:
                discrepancies.append(
                    SettlementDiscrepancy(
                        transaction_id=txid,
                        channel=gw_t.channel,
                        internal_amount=0.0,
                        gateway_amount=gw_t.amount,
                        discrepancy_amount=gw_t.amount,
                        discrepancy_type="Missing in Internal",
                        notes="Deposited in gateway but missing in internal billing records.",
                    )
                )

        total_txns = len(internal_txns) + len([t for t in gateway_txns if t.transaction_id not in internal_map])
        matched_count = len(matched_records)
        match_rate = (matched_count / total_txns * 100.0) if total_txns > 0 else 100.0
        total_matched_amt = sum(r["amount"] for r in matched_records)
        total_discrepancy_amt = sum(abs(d.discrepancy_amount) for d in discrepancies)

        summary_stats = {
            "total_transactions": total_txns,
            "matched_count": matched_count,
            "discrepancy_count": len(discrepancies),
            "match_rate": round(match_rate, 2),
            "total_matched_amount": round(total_matched_amt, 2),
            "total_discrepancy_amount": round(total_discrepancy_amt, 2),
        }

        return matched_records, discrepancies, summary_stats
