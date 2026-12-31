"""
Dashboard route.
"""

from flask import Blueprint, redirect, render_template, request, url_for
from web.catalog import get_modules_by_team, get_categories, IR_MODULES, PAYMENT_MODULES, RECONCILIATION_MODULES
from core.source_files import SourceFileManager
from core.rule_engine import RuleEngineManager

dashboard_bp = Blueprint("dashboard", __name__)
source_manager = SourceFileManager()


@dashboard_bp.route("/dashboard")
def dashboard():
    """Main dashboard showing modules for the selected team."""
    selected_team = request.args.get("team", "ir").lower()
    if selected_team == "payment":
        return redirect(url_for("payment.payment_dashboard", tab="update"))
    if selected_team not in ("ir", "payment", "reconciliation"):
        selected_team = "ir"

    selected_view = request.args.get("view", "source-files").lower()
    if selected_view not in ("source-files", "modules"):
        selected_view = "source-files"

    modules = get_modules_by_team(selected_team)
    categories = get_categories(modules)

    # Source files status & active-rule filtering for IR Team
    source_slots = source_manager.get_slots()
    source_stats = source_manager.get_stats()
    uploaded_keys = {s["key"] for s in source_slots if s.get("is_uploaded")}

    from core.rule_engine import get_rule_source_slots
    all_rules = RuleEngineManager().load_rules()
    slot_total_rules = {}
    slot_active_rules = {}
    for r in all_rules:
        is_r_active = r.get("is_active", True)
        for sk in get_rule_source_slots(r):
            slot_total_rules[sk] = slot_total_rules.get(sk, 0) + 1
            if is_r_active:
                slot_active_rules[sk] = slot_active_rules.get(sk, 0) + 1

    active_source_slots = []
    optional_source_slots = []
    disabled_source_slots = []

    for s in source_slots:
        sk = s["key"]
        total_r = slot_total_rules.get(sk, 0)
        active_r = slot_active_rules.get(sk, 0)
        s["total_rules_count"] = total_r
        s["active_rules_count"] = active_r

        if total_r > 0 and active_r == 0:
            # All report rules on this slot were disabled in Rules Studio -> hide from upload & download
            disabled_source_slots.append(s)
        elif active_r > 0 or s.get("is_uploaded") or s.get("is_custom"):
            active_source_slots.append(s)
        else:
            optional_source_slots.append(s)

    # Mark each IR module with whether its required source slot is currently uploaded
    def _slot_has_file(req: str) -> bool:
        if req == "outlook":
            return True
        if req == "prebar":
            return ("prebar" in uploaded_keys) or ("prebar_skytech" in uploaded_keys)
        if req == "prebar_skytech":
            return ("prebar_skytech" in uploaded_keys) or ("prebar" in uploaded_keys)
        return req in uploaded_keys

    for m in modules:
        req_slots = m.source_slots or [m.source_required]
        m.has_source_file = any(_slot_has_file(req) for req in req_slots)

    active_ready_count = sum(1 for s in active_source_slots if s.get("is_uploaded"))
    active_total_count = len(active_source_slots)

    # Summary statistics for modules
    total_modules = len(modules)
    active_count = sum(1 for m in modules if m.status == "active")
    planned_count = total_modules - active_count

    teams_info = [
        {
            "id": "ir",
            "name": "IR",
            "full_name": "International Roaming",
            "icon": "fa-globe",
            "is_active": selected_team == "ir",
            "status": "active",
            "module_count": len(IR_MODULES),
            "active_module_count": sum(1 for m in IR_MODULES if m.status == "active"),
        },
        {
            "id": "payment",
            "name": "Payment",
            "full_name": "Payment Operations",
            "icon": "fa-credit-card",
            "is_active": selected_team == "payment",
            "status": "active",
            "module_count": len(PAYMENT_MODULES),
            "active_module_count": len(PAYMENT_MODULES),
        },
        {
            "id": "reconciliation",
            "name": "Reconciliation",
            "full_name": "Financial Reconciliation",
            "icon": "fa-scale-balanced",
            "is_active": selected_team == "reconciliation",
            "status": "planned",
            "module_count": len(RECONCILIATION_MODULES),
            "active_module_count": 0,
        },
    ]

    current_team_info = next(t for t in teams_info if t["id"] == selected_team)

    return render_template(
        "dashboard.html",
        selected_team=selected_team,
        selected_view=selected_view,
        current_team=current_team_info,
        teams=teams_info,
        modules=modules,
        categories=categories,
        total_modules=total_modules,
        active_count=active_count,
        planned_count=planned_count,
        source_slots=source_slots,
        source_stats=source_stats,
        active_source_slots=active_source_slots,
        optional_source_slots=optional_source_slots,
        disabled_source_slots=disabled_source_slots,
        active_ready_count=active_ready_count,
        active_total_count=active_total_count,
    )
