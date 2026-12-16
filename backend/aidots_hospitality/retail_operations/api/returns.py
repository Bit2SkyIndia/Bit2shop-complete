import frappe
from frappe.utils import flt, add_days, today, getdate


@frappe.whitelist()
def get_invoice_for_return(invoice_name):
    """Fetch original POS Invoice details for creating a return."""
    invoice = frappe.get_doc("POS Invoice", invoice_name)

    if invoice.docstatus != 1:
        frappe.throw("Only submitted invoices can be returned")

    if invoice.is_return:
        frappe.throw("This is already a return invoice")

    items = []
    for item in invoice.items:
        # Check how much has already been returned
        already_returned = flt(
            frappe.db.sql(
                """
                SELECT ABS(SUM(si.qty))
                FROM `tabPOS Invoice Item` si
                JOIN `tabPOS Invoice` inv ON inv.name = si.parent
                WHERE inv.return_against = %s
                  AND inv.docstatus = 1
                  AND si.item_code = %s
                """,
                (invoice_name, item.item_code),
            )[0][0]
            or 0
        )

        returnable_qty = flt(item.qty) - already_returned

        if returnable_qty > 0:
            items.append(
                {
                    "item_code": item.item_code,
                    "item_name": item.item_name,
                    "qty": item.qty,
                    "rate": item.rate,
                    "amount": item.amount,
                    "uom": item.uom,
                    "already_returned_qty": already_returned,
                    "returnable_qty": returnable_qty,
                }
            )

    return {
        "invoice_name": invoice.name,
        "customer": invoice.customer,
        "customer_name": invoice.customer_name,
        "posting_date": str(invoice.posting_date),
        "grand_total": invoice.grand_total,
        "items": items,
        "payments": [
            {"mode_of_payment": p.mode_of_payment, "amount": p.amount}
            for p in invoice.payments
        ],
    }


@frappe.whitelist()
def create_return(original_invoice, items, refund_mode=None):
    """Create a return POS Invoice against an original invoice.

    Args:
        original_invoice: Name of the original POS Invoice
        items: List of dicts with item_code and return_qty
        refund_mode: Payment mode for refund (e.g., "Cash", "Card")
    """
    if isinstance(items, str):
        items = frappe.parse_json(items)

    original = frappe.get_doc("POS Invoice", original_invoice)

    if original.docstatus != 1:
        frappe.throw("Only submitted invoices can be returned")

    # Create return invoice
    return_inv = frappe.new_doc("POS Invoice")
    return_inv.is_return = 1
    return_inv.return_against = original_invoice
    return_inv.customer = original.customer
    return_inv.company = original.company
    return_inv.pos_profile = original.pos_profile
    return_inv.selling_price_list = original.selling_price_list
    return_inv.currency = original.currency

    # Copy custom fields
    for field in ["custom_restaurant", "custom_order_type"]:
        if original.get(field):
            return_inv.set(field, original.get(field))

    # Add return items (negative qty)
    total_return_amount = 0
    for return_item in items:
        item_code = return_item.get("item_code")
        return_qty = flt(return_item.get("return_qty") or return_item.get("qty"))

        if return_qty <= 0:
            continue

        # Find matching item in original
        original_item = None
        for oi in original.items:
            if oi.item_code == item_code:
                original_item = oi
                break

        if not original_item:
            frappe.throw(f"Item {item_code} not found in original invoice")

        return_inv.append(
            "items",
            {
                "item_code": item_code,
                "item_name": original_item.item_name,
                "qty": -1 * return_qty,
                "rate": original_item.rate,
                "uom": original_item.uom,
                "warehouse": original_item.warehouse,
                "income_account": original_item.income_account,
                "cost_center": original_item.cost_center,
            },
        )

        total_return_amount += return_qty * flt(original_item.rate)

    if not return_inv.items:
        frappe.throw("No items to return")

    # Set payment for refund
    mode = refund_mode or (original.payments[0].mode_of_payment if original.payments else "Cash")
    return_inv.append(
        "payments",
        {
            "mode_of_payment": mode,
            "amount": -1 * total_return_amount,
        },
    )

    return_inv.insert()
    return_inv.submit()
    frappe.db.commit()

    return {
        "return_invoice": return_inv.name,
        "original_invoice": original_invoice,
        "customer": original.customer,
        "return_amount": total_return_amount,
        "refund_mode": mode,
        "items_returned": len(return_inv.items),
    }


@frappe.whitelist()
def check_return_eligibility(invoice_name, return_window_days=30):
    """Check if an invoice is eligible for return."""
    invoice = frappe.db.get_value(
        "POS Invoice",
        invoice_name,
        ["docstatus", "is_return", "posting_date", "grand_total", "customer"],
        as_dict=True,
    )

    if not invoice:
        return {"eligible": False, "reason": "Invoice not found"}

    if invoice.docstatus != 1:
        return {"eligible": False, "reason": "Invoice is not submitted"}

    if invoice.is_return:
        return {"eligible": False, "reason": "This is already a return invoice"}

    # Check return window
    return_window_days = int(return_window_days)
    deadline = add_days(invoice.posting_date, return_window_days)
    if getdate(today()) > getdate(deadline):
        return {
            "eligible": False,
            "reason": f"Return window of {return_window_days} days has expired",
        }

    # Check if fully returned already
    total_returned = flt(
        frappe.db.sql(
            """
            SELECT ABS(SUM(grand_total))
            FROM `tabPOS Invoice`
            WHERE return_against = %s AND docstatus = 1
            """,
            invoice_name,
        )[0][0]
        or 0
    )

    if total_returned >= flt(invoice.grand_total):
        return {"eligible": False, "reason": "Invoice has been fully returned"}

    return {
        "eligible": True,
        "invoice_name": invoice_name,
        "customer": invoice.customer,
        "grand_total": invoice.grand_total,
        "already_returned": total_returned,
        "returnable_amount": flt(invoice.grand_total) - total_returned,
        "return_deadline": str(deadline),
    }


@frappe.whitelist()
def get_return_history(customer=None, from_date=None, to_date=None, limit=50):
    """List return invoices with filters."""
    conditions = ["inv.is_return = 1", "inv.docstatus = 1"]
    params = []

    if customer:
        conditions.append("inv.customer = %s")
        params.append(customer)

    if from_date:
        conditions.append("inv.posting_date >= %s")
        params.append(from_date)

    if to_date:
        conditions.append("inv.posting_date <= %s")
        params.append(to_date)

    params.append(int(limit))

    returns = frappe.db.sql(
        """
        SELECT
            inv.name,
            inv.return_against,
            inv.customer,
            inv.customer_name,
            inv.posting_date,
            ABS(inv.grand_total) as return_amount,
            inv.status
        FROM `tabPOS Invoice` inv
        WHERE {conditions}
        ORDER BY inv.posting_date DESC
        LIMIT %s
        """.format(conditions=" AND ".join(conditions)),
        params,
        as_dict=True,
    )

    return returns
