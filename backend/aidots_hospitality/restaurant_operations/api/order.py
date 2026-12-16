import frappe
from frappe import _
from frappe.utils import nowdate, nowtime


@frappe.whitelist()
def get_orders(restaurant=None, branch=None, status=None, limit=50):
    """Get POS orders with optional filters"""
    filters = {"docstatus": ["in", [0, 1]]}

    if restaurant:
        filters["custom_restaurant"] = restaurant
    if status:
        if status == "To Bill":
            filters["status"] = "Draft"
        else:
            filters["status"] = status

    orders = frappe.get_all(
        "POS Invoice",
        filters=filters,
        fields=[
            "name", "customer", "customer_name", "grand_total",
            "currency", "posting_date", "posting_time",
            "custom_restaurant_table as restaurant_table",
            "custom_restaurant as restaurant",
            "custom_order_type as order_type",
            "custom_waiter as waiter",
            "status"
        ],
        order_by="posting_date desc, posting_time desc",
        limit=limit
    )

    # Attach a friendly waiter name (full_name, else the email local-part) so the
    # Orders list can show who served each bill. Resolved once per distinct user.
    _cache = {}
    for o in orders:
        uid = o.get("waiter")
        if not uid:
            o["waiter_name"] = None
            continue
        if uid not in _cache:
            _cache[uid] = frappe.db.get_value("User", uid, "full_name") or uid.split("@")[0]
        o["waiter_name"] = _cache[uid]

    return orders


@frappe.whitelist()
def set_order_waiter(invoice, waiter=None):
    """Reassign the serving waiter on an OPEN order (shift handoff). Only a draft
    (unpaid, docstatus 0) order can be reassigned. custom_waiter is a Link→User,
    so a non-User value is rejected rather than saved (would break the doc)."""
    if not invoice or not frappe.db.exists("POS Invoice", invoice):
        frappe.throw("Order not found")

    docstatus = frappe.db.get_value("POS Invoice", invoice, "docstatus")
    if docstatus != 0:
        frappe.throw("Only an open (unpaid) order's waiter can be changed")

    if waiter in (None, "", "null", "None"):
        waiter = None
    elif not frappe.db.exists("User", waiter):
        frappe.throw("Unknown waiter")

    doc = frappe.get_doc("POS Invoice", invoice)
    doc.custom_waiter = waiter
    doc.save(ignore_permissions=True)
    frappe.db.commit()

    nm = None
    if waiter:
        nm = frappe.db.get_value("User", waiter, "full_name") or waiter.split("@")[0]
    return {"invoice": invoice, "waiter": waiter, "waiter_name": nm}


@frappe.whitelist()
def get_waiter_orders(restaurant=None, branch=None, date=None):
    """Today's (or a given day's) orders grouped BY WAITER, for a manager view.
    Returns a list of waiter buckets sorted by sales, each with its orders and
    totals. Scoped to the caller's active restaurant when none is passed."""
    day = date or nowdate()

    if not restaurant:
        try:
            from aidots_hospitality.restaurant_operations.api.table import _current_restaurant
            restaurant = _current_restaurant()
        except Exception:
            restaurant = None

    filters = {"docstatus": ["in", [0, 1]], "posting_date": day}
    if restaurant:
        filters["custom_restaurant"] = restaurant
    if branch:
        filters["branch"] = branch

    rows = frappe.get_all(
        "POS Invoice",
        filters=filters,
        fields=[
            "name", "customer_name", "grand_total", "status", "posting_time",
            "custom_restaurant_table as restaurant_table",
            "custom_order_type as order_type",
            "custom_waiter as waiter",
        ],
        order_by="posting_time desc",
    )

    name_cache = {}

    def _rn(uid):
        if not uid:
            return "Unassigned"
        if uid not in name_cache:
            name_cache[uid] = frappe.db.get_value("User", uid, "full_name") or uid.split("@")[0]
        return name_cache[uid]

    buckets = {}
    for r in rows:
        key = r.get("waiter") or ""
        b = buckets.get(key)
        if b is None:
            b = {
                "waiter": key or None,
                "waiter_name": _rn(r.get("waiter")),
                "orders": [],
                "order_count": 0,
                "total_sales": 0.0,
            }
            buckets[key] = b
        b["orders"].append({
            "name": r.get("name"),
            "customer_name": r.get("customer_name"),
            "restaurant_table": r.get("restaurant_table"),
            "order_type": r.get("order_type"),
            "grand_total": r.get("grand_total") or 0,
            "status": r.get("status"),
            "posting_time": str(r.get("posting_time")),
        })
        b["order_count"] += 1
        b["total_sales"] += (r.get("grand_total") or 0)

    return {
        "date": str(day),
        "waiters": sorted(buckets.values(), key=lambda x: x["total_sales"], reverse=True),
    }


@frappe.whitelist()
def get_order_details(invoice_name):
    """Get detailed order information"""
    invoice = frappe.get_doc("POS Invoice", invoice_name)

    items = []
    for item in invoice.items:
        items.append({
            "item_code": item.item_code,
            "item_name": item.item_name,
            "qty": item.qty,
            "rate": item.rate,
            "amount": item.amount,
            "uom": item.uom,
            "comments": item.get("custom_comments") or ""
        })

    return {
        "name": invoice.name,
        "customer": invoice.customer,
        "customer_name": invoice.customer_name,
        "grand_total": invoice.grand_total,
        "net_total": invoice.net_total,
        "total_taxes": invoice.total_taxes_and_charges,
        "discount_amount": invoice.discount_amount,
        "posting_date": str(invoice.posting_date),
        "posting_time": str(invoice.posting_time),
        "restaurant_table": invoice.get("custom_restaurant_table"),
        "restaurant": invoice.get("custom_restaurant"),
        "order_type": invoice.get("custom_order_type"),
        "waiter": invoice.get("custom_waiter"),
        "no_of_pax": invoice.get("custom_no_of_pax"),
        "status": invoice.status,
        "items": items,
        "payments": [
            {"mode": p.mode_of_payment, "amount": p.amount}
            for p in invoice.payments
        ]
    }


@frappe.whitelist()
def create_order(
    customer,
    items,
    restaurant_table=None,
    pos_profile=None,
    restaurant=None,
    order_type=None,
    waiter=None,
    no_of_pax=None,
    comments=None
):
    """Create a new POS order"""
    import json

    if isinstance(items, str):
        items = json.loads(items)

    if not pos_profile:
        frappe.throw(_("POS Profile is required"))

    pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)

    # Create POS Invoice
    invoice = frappe.new_doc("POS Invoice")
    invoice.customer = customer
    invoice.pos_profile = pos_profile
    invoice.company = pos_profile_doc.company
    invoice.selling_price_list = pos_profile_doc.selling_price_list
    invoice.posting_date = nowdate()
    invoice.posting_time = nowtime()

    # Set custom restaurant fields
    if restaurant_table:
        invoice.custom_restaurant_table = restaurant_table
        # Update table status
        frappe.db.set_value(
            "Restaurant Table",
            restaurant_table,
            {"status": "Occupied", "current_invoice": invoice.name}
        )
    if restaurant:
        invoice.custom_restaurant = restaurant
    if order_type:
        invoice.custom_order_type = order_type
    # Never attribute an order to the role-less OWNER/counter account (named
    # after the shop, not a real waiter). Dropping it lets the table's SECTION
    # waiter / a later real claim own the table instead.
    if waiter and (frappe.db.get_value("User", waiter, "custom_pos_role") or "").strip():
        invoice.custom_waiter = waiter
    if no_of_pax:
        invoice.custom_no_of_pax = no_of_pax
    if comments:
        invoice.custom_comments = comments

    # Add items
    for item in items:
        invoice.append("items", {
            "item_code": item["item_code"],
            "qty": item.get("qty", 1),
            "rate": item.get("rate", 0)
        })

    invoice.insert()

    return {
        "status": "success",
        "invoice": invoice.name,
        "grand_total": invoice.grand_total
    }


@frappe.whitelist()
def update_order(invoice_name, items, comments=None):
    """Update an existing POS order"""
    import json

    if isinstance(items, str):
        items = json.loads(items)

    invoice = frappe.get_doc("POS Invoice", invoice_name)

    if invoice.docstatus != 0:
        frappe.throw(_("Cannot modify submitted invoice"))

    # Clear existing items
    invoice.items = []

    # Add updated items
    for item in items:
        invoice.append("items", {
            "item_code": item["item_code"],
            "qty": item.get("qty", 1),
            "rate": item.get("rate", 0)
        })

    invoice.save()

    return {
        "status": "success",
        "invoice": invoice.name,
        "grand_total": invoice.grand_total
    }


@frappe.whitelist()
def submit_order(invoice_name, payments=None):
    """Submit/finalize an order with payment"""
    import json

    if isinstance(payments, str):
        payments = json.loads(payments)

    invoice = frappe.get_doc("POS Invoice", invoice_name)

    if invoice.docstatus != 0:
        frappe.throw(_("Invoice already submitted"))

    # Add payments
    if payments:
        invoice.payments = []
        for payment in payments:
            invoice.append("payments", {
                "mode_of_payment": payment["mode_of_payment"],
                "amount": payment["amount"]
            })

    invoice.submit()

    # Free up table if applicable
    if invoice.get("custom_restaurant_table"):
        frappe.db.set_value(
            "Restaurant Table",
            invoice.custom_restaurant_table,
            {"status": "Available", "current_invoice": None}
        )

    frappe.db.commit()

    return {
        "status": "success",
        "invoice": invoice.name,
        "message": "Order submitted successfully"
    }


@frappe.whitelist()
def cancel_order(invoice_name, reason=None):
    """Cancel an order"""
    invoice = frappe.get_doc("POS Invoice", invoice_name)

    # Store table reference before deletion
    restaurant_table = invoice.get("custom_restaurant_table")

    if invoice.docstatus == 0:
        # Draft - just delete
        invoice.delete()
    elif invoice.docstatus == 1:
        # Submitted - cancel
        invoice.cancel()

    # Free up table if applicable
    if restaurant_table:
        frappe.db.set_value(
            "Restaurant Table",
            restaurant_table,
            {"status": "Available", "current_invoice": None}
        )

    frappe.db.commit()

    return {
        "status": "success",
        "message": "Order cancelled successfully"
    }
