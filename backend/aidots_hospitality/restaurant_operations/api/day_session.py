import frappe
from frappe import _
from frappe.utils import nowdate, nowtime, flt, getdate, get_datetime


@frappe.whitelist()
def open_session(pos_profile, opening_balance=0, remarks=None):
    """
    Open a new POS session (Day Opening)
    Uses ERPNext's standard POS Opening Entry doctype
    """
    # Check if there's already an open session for this profile
    existing = get_current_session(pos_profile)
    if existing:
        frappe.throw(_("There is already an open session for this POS Profile. Please close it first."))

    pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)
    user = frappe.session.user

    # Create POS Opening Entry
    opening = frappe.new_doc("POS Opening Entry")
    opening.pos_profile = pos_profile
    opening.user = user
    opening.company = pos_profile_doc.company
    opening.period_start_date = get_datetime()
    opening.posting_date = nowdate()

    # Add opening balance
    if flt(opening_balance) > 0:
        # Get the default cash mode of payment
        cash_mode = get_cash_mode_of_payment(pos_profile_doc)
        if cash_mode:
            opening.append("balance_details", {
                "mode_of_payment": cash_mode,
                "opening_amount": flt(opening_balance)
            })

    # Add remarks if provided
    if remarks:
        opening.set_opening_remarks = remarks

    opening.insert()
    opening.submit()

    frappe.db.commit()

    return {
        "status": "success",
        "session_id": opening.name,
        "pos_profile": pos_profile,
        "user": user,
        "opening_balance": flt(opening_balance),
        "opened_at": str(opening.period_start_date),
        "message": _("Day opened successfully")
    }


@frappe.whitelist()
def close_session(pos_profile, closing_balance=0, remarks=None):
    """
    Close the current POS session (Day Closing)
    Creates a POS Closing Entry linked to the Opening Entry
    """
    # Get current open session
    opening = get_current_session(pos_profile)
    if not opening:
        frappe.throw(_("No open session found for this POS Profile"))

    user = frappe.session.user
    pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)

    # Get session summary (sales totals)
    summary = get_session_summary(opening.name, pos_profile)

    # Create POS Closing Entry
    closing = frappe.new_doc("POS Closing Entry")
    closing.pos_profile = pos_profile
    closing.user = user
    closing.company = pos_profile_doc.company
    closing.pos_opening_entry = opening.name
    closing.period_start_date = opening.period_start_date
    closing.period_end_date = get_datetime()
    closing.posting_date = nowdate()
    closing.posting_time = nowtime()

    # Add payment reconciliation
    cash_mode = get_cash_mode_of_payment(pos_profile_doc)
    if cash_mode:
        expected_cash = flt(summary.get("opening_balance", 0)) + flt(summary.get("total_cash_sales", 0))

        closing.append("payment_reconciliation", {
            "mode_of_payment": cash_mode,
            "opening_amount": flt(summary.get("opening_balance", 0)),
            "expected_amount": expected_cash,
            "closing_amount": flt(closing_balance),
            "difference": flt(closing_balance) - expected_cash
        })

    # Add POS transactions
    invoices = get_session_invoices(opening.name, pos_profile, opening.period_start_date)
    for inv in invoices:
        closing.append("pos_transactions", {
            "pos_invoice": inv.name,
            "posting_date": inv.posting_date,
            "grand_total": inv.grand_total,
            "customer": inv.customer
        })

    # Set totals
    closing.grand_total = flt(summary.get("total_sales", 0))
    closing.net_total = flt(summary.get("net_total", 0))
    closing.total_quantity = flt(summary.get("total_qty", 0))

    if remarks:
        closing.remarks = remarks

    closing.insert()
    closing.submit()

    frappe.db.commit()

    return {
        "status": "success",
        "session_id": opening.name,
        "closing_entry": closing.name,
        "total_sales": flt(summary.get("total_sales", 0)),
        "total_cash_sales": flt(summary.get("total_cash_sales", 0)),
        "expected_balance": flt(summary.get("opening_balance", 0)) + flt(summary.get("total_cash_sales", 0)),
        "closing_balance": flt(closing_balance),
        "difference": flt(closing_balance) - (flt(summary.get("opening_balance", 0)) + flt(summary.get("total_cash_sales", 0))),
        "order_count": summary.get("order_count", 0),
        "closed_at": str(closing.period_end_date),
        "message": _("Day closed successfully")
    }


@frappe.whitelist()
def get_current_session(pos_profile):
    """Get the current open POS session for the given profile"""
    opening = frappe.db.get_value(
        "POS Opening Entry",
        {
            "pos_profile": pos_profile,
            "status": "Open",
            "docstatus": 1
        },
        ["name", "user", "period_start_date", "posting_date"],
        as_dict=True
    )

    if opening:
        # Get opening balance
        balance_details = frappe.get_all(
            "POS Opening Entry Detail",
            filters={"parent": opening.name},
            fields=["mode_of_payment", "opening_amount"]
        )
        opening_balance = sum(flt(d.opening_amount) for d in balance_details)

        return frappe._dict({
            "name": opening.name,
            "user": opening.user,
            "period_start_date": opening.period_start_date,
            "posting_date": opening.posting_date,
            "opening_balance": opening_balance,
            "status": "open"
        })

    return None


@frappe.whitelist()
def get_session_summary(opening_entry, pos_profile):
    """Get summary of sales for the current session"""
    opening = frappe.get_doc("POS Opening Entry", opening_entry) if isinstance(opening_entry, str) else opening_entry

    # Get opening balance
    opening_balance = 0
    for detail in opening.balance_details:
        opening_balance += flt(detail.opening_amount)

    # Get invoices created during this session
    invoices = get_session_invoices(opening.name, pos_profile, opening.period_start_date)

    total_sales = 0
    net_total = 0
    total_tax = 0
    total_discount = 0
    total_qty = 0
    total_cash_sales = 0
    total_card_sales = 0
    total_upi_sales = 0
    total_other_sales = 0
    order_count = len(invoices)

    for inv in invoices:
        total_sales += flt(inv.grand_total)
        net_total += flt(inv.net_total)
        total_tax += flt(inv.total_taxes_and_charges)
        total_discount += flt(inv.discount_amount)
        total_qty += flt(inv.total_qty)

        # Get payment breakdown
        payments = frappe.get_all(
            "POS Invoice Payment",
            filters={"parent": inv.name},
            fields=["mode_of_payment", "amount"]
        )

        for payment in payments:
            mode = payment.mode_of_payment.lower()
            amount = flt(payment.amount)

            if "cash" in mode:
                total_cash_sales += amount
            elif "card" in mode or "credit" in mode or "debit" in mode:
                total_card_sales += amount
            elif "upi" in mode or "gpay" in mode or "phonepe" in mode or "paytm" in mode:
                total_upi_sales += amount
            else:
                total_other_sales += amount

    return {
        "opening_balance": opening_balance,
        "total_sales": total_sales,
        "net_total": net_total,
        "total_tax": total_tax,
        "total_discount": total_discount,
        "total_qty": total_qty,
        "total_cash_sales": total_cash_sales,
        "total_card_sales": total_card_sales,
        "total_upi_sales": total_upi_sales,
        "total_other_sales": total_other_sales,
        "order_count": order_count,
        "expected_cash_balance": opening_balance + total_cash_sales
    }


@frappe.whitelist()
def get_session_invoices(opening_entry, pos_profile, start_date):
    """Get all POS invoices created during this session"""
    return frappe.get_all(
        "POS Invoice",
        filters={
            "pos_profile": pos_profile,
            "posting_date": [">=", getdate(start_date)],
            "docstatus": ["in", [0, 1]]
        },
        fields=[
            "name", "customer", "customer_name", "grand_total",
            "net_total", "total_taxes_and_charges", "discount_amount",
            "total_qty", "posting_date", "posting_time", "status"
        ],
        order_by="posting_date desc, posting_time desc"
    )


@frappe.whitelist()
def check_session_status(pos_profile):
    """Check if there's an open session for the POS profile"""
    session = get_current_session(pos_profile)

    if session:
        summary = get_session_summary(session.name, pos_profile)
        return {
            "has_open_session": True,
            "session_id": session.name,
            "user": session.user,
            "opened_at": str(session.period_start_date),
            "opening_balance": session.opening_balance,
            "summary": summary
        }

    return {
        "has_open_session": False,
        "session_id": None
    }


@frappe.whitelist()
def get_session_history(pos_profile=None, from_date=None, to_date=None, limit=20):
    """Get history of closed POS sessions"""
    filters = {"docstatus": 1}

    if pos_profile:
        filters["pos_profile"] = pos_profile
    if from_date:
        filters["posting_date"] = [">=", from_date]
    if to_date:
        if "posting_date" in filters:
            filters["posting_date"] = ["between", [from_date, to_date]]
        else:
            filters["posting_date"] = ["<=", to_date]

    sessions = frappe.get_all(
        "POS Closing Entry",
        filters=filters,
        fields=[
            "name", "pos_profile", "user", "period_start_date",
            "period_end_date", "grand_total", "net_total",
            "total_quantity", "posting_date"
        ],
        order_by="period_end_date desc",
        limit=limit
    )

    return sessions


def get_cash_mode_of_payment(pos_profile_doc):
    """Get the default cash mode of payment from POS Profile"""
    for payment in pos_profile_doc.payments:
        if "cash" in payment.mode_of_payment.lower():
            return payment.mode_of_payment

    # Fallback to first payment method or default
    if pos_profile_doc.payments:
        return pos_profile_doc.payments[0].mode_of_payment

    return "Cash"
