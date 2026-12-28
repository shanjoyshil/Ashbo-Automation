"""
Module catalog for Operations Automation System.

Defines:
- Credit Limit (Outlook Live Core Module)
- Dynamic Report Rules loaded from RuleEngineManager
- Planned modules for Payment & Reconciliation teams
"""

from dataclasses import dataclass, field
from typing import List, Optional
from core.rule_engine import RuleEngineManager


@dataclass
class ReportModule:
    id: str
    title: str
    description: str
    category: str
    source_required: str  # slot key required for generation
    icon: str
    status: str  # 'active' or 'ready' or 'planned'
    badge: str
    route: Optional[str] = None
    generate_action: Optional[str] = None
    frequency: str = "On Demand"
    tags: str = ""
    is_dynamic_rule: bool = False
    filter_count: int = 0
    is_mail_table: bool = False
    has_source_file: bool = True
    source_slots: List[str] = field(default_factory=list)


# Reports primarily shared via bordered HTML/Excel table copy in email rather than raw file attachment
MAIL_TABLE_RULE_IDS = {
    "welcome_call_corporate",
    "enhancement_daily_activation_ind",
    "enhancement_corporate_ind",
}


# 0. Live Outlook Core Module
CREDIT_LIMIT_MODULE = ReportModule(
    id="credit-limit",
    title="Credit Limit",
    description="Process and extract credit limit requests from Outlook emails with automated MSISDN extraction.",
    category="Credit Operations",
    source_required="outlook",
    icon="fa-file-invoice-dollar",
    status="active",
    badge="Live Outlook",
    route="credit_limit.credit_limit",
    frequency="On Demand",
    tags="credit limit outlook email msisdn excel",
    is_dynamic_rule=False,
    filter_count=0,
    has_source_file=False,
)

IR_EVENING_MODULE = ReportModule(
    id="ir-evening",
    title="IR Report (Evening)",
    description="Scan selected date Outlook chain mails for Prepaid Activation, Postpaid Activation, and Card Update summaries.",
    category="Evening Operations",
    source_required="outlook",
    icon="fa-envelope-open-text",
    status="active",
    badge="Live Outlook",
    route="ir_evening.ir_evening",
    frequency="Daily Evening",
    tags="ir report evening outlook prepaid postpaid card update msisdn excel",
    is_dynamic_rule=False,
    filter_count=0,
    has_source_file=False,
)

IR_UNBILL_MODULE = ReportModule(
    id="ir-unbill",
    title="IR Unbill",
    description="Consolidate Roaming Subscribers & Airtel IR Local Info into Database.xlsx, search MSISDNs, and generate unbill reports.",
    category="Unbill Operations",
    source_required="ir_unbill",
    icon="fa-file-invoice",
    status="active",
    badge="Database Hub",
    route="ir_unbill.ir_unbill",
    frequency="On Demand",
    tags="ir unbill roaming subscribers airtel local info database msisdn excel",
    is_dynamic_rule=False,
    filter_count=0,
    has_source_file=False,
)


# Core interactive operations modules (standalone tools accessed via sidebar)
CORE_OPERATIONS_MODULES: List[ReportModule] = [
    CREDIT_LIMIT_MODULE,
    IR_EVENING_MODULE,
    IR_UNBILL_MODULE,
]


def get_dynamic_ir_modules() -> List[ReportModule]:
    """Load dynamic report download modules from rule engine."""
    modules: List[ReportModule] = []

    try:
        rule_mgr = RuleEngineManager()
        rules = rule_mgr.load_rules()
        for r in rules:
            if not r.get("is_active", True):
                continue

            r_id = r.get("id")
            title = r.get("title") or "Custom Report"
            category = r.get("category") or "Custom Reports"
            from core.rule_engine import get_rule_source_slots
            slots_list = get_rule_source_slots(r)
            slot = slots_list[0]
            filters = r.get("filters") or []

            modules.append(
                ReportModule(
                    id=r_id,
                    title=title,
                    description=r.get("description") or f"Rule-based report filtering on {', '.join(slots_list)}.",
                    category=category,
                    source_required=slot,
                    source_slots=slots_list,
                    icon=r.get("icon") or "fa-file-lines",
                    status="ready",
                    badge=r.get("badge") or "Dynamic Rule",
                    generate_action=r_id,
                    frequency=r.get("frequency") or "Daily",
                    tags=f"{title.lower()} {category.lower()} {slot.lower()} dynamic rule",
                    is_dynamic_rule=True,
                    filter_count=len(filters),
                    is_mail_table=(r_id in MAIL_TABLE_RULE_IDS) or bool(r.get("mail_table_mode")),
                )
            )
    except Exception:
        # Fallback if rule file cannot be loaded
        pass

    return modules


# Static module list for compatibility with tests / imports
IR_MODULES: List[ReportModule] = get_dynamic_ir_modules()

# Active & operational modules for the Payment Team
PAYMENT_MODULES: List[ReportModule] = [
    ReportModule(
        id="daily-collection-reconciliation",
        title="Daily Collection Summary",
        description="Consolidated overview of all digital, banking, and counter payment collections across channels.",
        category="Collections",
        source_required="payment",
        icon="fa-wallet",
        status="active",
        badge="Active Hub",
        route="payment.payment_collections",
        frequency="Daily",
    ),
    ReportModule(
        id="payment-gateway-settlement",
        title="Gateway Settlement Feed",
        description="Automated matching of payment gateway batch deposits against internal billing transactions.",
        category="Settlement",
        source_required="payment",
        icon="fa-credit-card",
        status="active",
        badge="Active Hub",
        route="payment.gateway_settlement",
        frequency="Daily",
    ),
]

# Planned modules for the Reconciliation Team
RECONCILIATION_MODULES: List[ReportModule] = [
    ReportModule(
        id="billing-vs-ledger-reconciliation",
        title="Billing vs General Ledger",
        description="End-of-month reconciliation between customer billing revenue subledger and ERP general ledger.",
        category="Ledger",
        source_required="reconciliation",
        icon="fa-book",
        status="planned",
        badge="Planned",
        frequency="Monthly",
    ),
]


def get_modules_by_team(team: str) -> List[ReportModule]:
    """Retrieve report modules for the specified team."""
    team = (team or "ir").lower()
    if team == "payment":
        return PAYMENT_MODULES
    if team == "reconciliation":
        return RECONCILIATION_MODULES
    return get_dynamic_ir_modules()


def get_categories(modules: List[ReportModule]) -> List[str]:
    """Extract sorted unique categories from a module list."""
    cats = sorted(list({m.category for m in modules}))
    return ["All"] + cats
