import frappe
from frappe.utils import flt, today


@frappe.whitelist()
def get_customer_loyalty(customer):
    """Get customer's loyalty program details and current points balance."""
    loyalty_program = frappe.db.get_value("Customer", customer, "loyalty_program")

    if not loyalty_program:
        return {"customer": customer, "loyalty_program": None, "loyalty_points": 0}

    from erpnext.accounts.doctype.loyalty_program.loyalty_program import (
        get_loyalty_program_details_with_points,
    )

    company = frappe.defaults.get_user_default("Company")
    details = get_loyalty_program_details_with_points(
        customer, company=company, loyalty_program=loyalty_program
    )

    return {
        "customer": customer,
        "loyalty_program": loyalty_program,
        "loyalty_points": details.get("loyalty_points", 0) if details else 0,
        "conversion_factor": details.get("conversion_factor", 0) if details else 0,
        "loyalty_program_tier": details.get("tier_name") if details else None,
        "redeemable_amount": (
            flt(details.get("loyalty_points", 0)) * flt(details.get("conversion_factor", 0))
            if details
            else 0
        ),
    }


@frappe.whitelist()
def get_loyalty_programs():
    """List all active loyalty programs."""
    programs = frappe.get_all(
        "Loyalty Program",
        filters={"from_date": ["<=", today()]},
        fields=[
            "name", "loyalty_program_name", "loyalty_program_type",
            "from_date", "to_date", "auto_opt_in",
            "conversion_factor", "expiry_duration",
        ],
        order_by="loyalty_program_name",
    )

    # Filter out expired programs
    active = []
    for p in programs:
        if not p.to_date or str(p.to_date) >= today():
            active.append(p)

    return active


@frappe.whitelist()
def get_points_history(customer, loyalty_program=None, limit=50):
    """Get loyalty point transaction history for a customer."""
    filters = {"customer": customer}
    if loyalty_program:
        filters["loyalty_program"] = loyalty_program

    entries = frappe.get_all(
        "Loyalty Point Entry",
        filters=filters,
        fields=[
            "name", "loyalty_program", "loyalty_points", "purchase_amount",
            "posting_date", "expiry_date", "invoice_type", "invoice",
            "loyalty_program_tier", "redeem_against",
        ],
        order_by="posting_date desc",
        limit=int(limit),
    )

    return entries


@frappe.whitelist()
def calculate_loyalty_points(customer, amount):
    """Preview how many loyalty points a purchase amount would earn."""
    loyalty_program = frappe.db.get_value("Customer", customer, "loyalty_program")

    if not loyalty_program:
        return {"points": 0, "loyalty_program": None}

    program = frappe.get_doc("Loyalty Program", loyalty_program)
    amount = flt(amount)

    # Find applicable collection rule
    earned_points = 0
    for rule in program.collection_rules:
        min_spent = flt(rule.min_spent)
        if amount >= min_spent:
            earned_points = int(amount / flt(rule.collection_factor)) * int(rule.loyalty_points)

    return {
        "points": earned_points,
        "loyalty_program": loyalty_program,
        "conversion_factor": flt(program.conversion_factor),
        "redeemable_value": earned_points * flt(program.conversion_factor),
    }


@frappe.whitelist()
def redeem_points(customer, points, invoice=None):
    """Redeem loyalty points for a customer. Returns the monetary value."""
    points = int(points)
    if points <= 0:
        frappe.throw("Points must be positive")

    loyalty_program = frappe.db.get_value("Customer", customer, "loyalty_program")
    if not loyalty_program:
        frappe.throw(f"Customer {customer} has no loyalty program")

    company = frappe.defaults.get_user_default("Company")

    from erpnext.accounts.doctype.loyalty_program.loyalty_program import (
        get_loyalty_program_details_with_points,
    )

    details = get_loyalty_program_details_with_points(
        customer, company=company, loyalty_program=loyalty_program
    )

    available = details.get("loyalty_points", 0) if details else 0
    if points > available:
        frappe.throw(f"Insufficient points. Available: {available}, Requested: {points}")

    conversion_factor = flt(details.get("conversion_factor", 0))
    redemption_amount = points * conversion_factor

    return {
        "points_redeemed": points,
        "redemption_amount": redemption_amount,
        "remaining_points": available - points,
        "loyalty_program": loyalty_program,
        "conversion_factor": conversion_factor,
    }
