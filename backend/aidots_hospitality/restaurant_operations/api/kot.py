import json
import frappe
from frappe import _
from frappe.utils import now_datetime


def load_json(data):
    """Load JSON data or return as is if it's already a Python dictionary"""
    if isinstance(data, str):
        return json.loads(data)
    return data


def _load_invoice(invoice_id):
    """Load the invoice behind a KOT from whichever doctype it is.

    Dine-in / send-to-kitchen orders are POS Invoices, but a PAID counter /
    PARCEL sale is a Sales Invoice. Hard-coding "POS Invoice" made generate_kot
    throw (DoesNotExist) for a parcel, so its KOT was never created. Try both.
    """
    for doctype in ("POS Invoice", "Sales Invoice"):
        if frappe.db.exists(doctype, invoice_id):
            return frappe.get_doc(doctype, invoice_id)
    return None


def create_order_items(items):
    """Create a list of order items from input items"""
    order_items = []
    for item in items:
        order_item = {
            "item_code": item.get("item", item.get("item_code")),
            "qty": item["qty"],
            "item_name": item["item_name"],
            "comments": item.get("comment", item.get("comments", "")),
        }
        order_items.append(order_item)
    return order_items


def get_production_item_groups(branch):
    """Get all production item groups for a given branch"""
    productions = frappe.db.get_all(
        "Production Unit",
        filters={"branch": branch},
        fields=["name"]
    )

    if not productions:
        return set()

    all_groups = set()
    for production in productions:
        groups = frappe.get_all(
            "Production Item Groups",
            fields=["item_group"],
            filters={
                "parent": production.name,
                "parenttype": "Production Unit",
            },
        )
        for g in groups:
            all_groups.add(g.item_group)

    return all_groups


@frappe.whitelist()
def generate_kot(
    invoice_id,
    customer,
    restaurant_table=None,
    current_items=[],
    previous_items=[],
    comments=None,
    pos_profile_id=None
):
    """
    Generate KOT (Kitchen Order Ticket) from order items
    Compares current and previous items to determine new/modified/cancelled items
    """
    current_items = load_json(current_items)
    previous_items = load_json(previous_items)

    new_order_items = create_order_items(current_items)
    prev_order_items = create_order_items(previous_items)

    # Compare arrays to find new/modified items
    final_items = compare_arrays(new_order_items, prev_order_items)
    removed_items = get_removed_items(prev_order_items, new_order_items)

    # Get POS Profile details (invoice may be a POS Invoice OR a Sales Invoice
    # for a paid parcel/counter sale).
    pos_invoice = _load_invoice(invoice_id)
    if not pos_profile_id and pos_invoice:
        pos_profile_id = pos_invoice.get("pos_profile")

    pos_profile = frappe.get_doc("POS Profile", pos_profile_id)
    branch = getattr(pos_profile, 'branch', None)

    # Separate positive and negative quantity items
    positive_items = [item for item in final_items if int(item["qty"]) > 0]
    negative_items = [item for item in final_items if int(item["qty"]) <= 0]
    cancel_items = negative_items + removed_items

    kots_created = []

    # Process new order items
    if positive_items:
        kots = process_kot_items(
            invoice_id, customer, restaurant_table, positive_items,
            comments, pos_profile_id, branch, "New Order"
        )
        kots_created.extend(kots)

    # Process cancelled items
    if cancel_items:
        kots = process_kot_items(
            invoice_id, customer, restaurant_table, cancel_items,
            comments, pos_profile_id, branch, "Partially cancelled",
            is_cancel=True, invoice_items=prev_order_items
        )
        kots_created.extend(kots)

    return {
        "status": "success",
        "message": f"{len(kots_created)} KOT(s) created",
        "kots": kots_created
    }


def process_kot_items(
    invoice_id, customer, restaurant_table, items,
    comments, pos_profile_id, branch, kot_type,
    is_cancel=False, invoice_items=None
):
    """Process items and create KOT documents by production unit"""
    kots_created = []

    filters = {"branch": branch} if branch else {}
    productions = frappe.db.get_all(
        "Production Unit",
        filters=filters,
        fields=["name"]
    )

    if not productions:
        frappe.throw(
            _("No Production Unit found{0}. Please create one first.").format(
                f" for branch {branch}" if branch else ""
            )
        )

    # Track which items got routed to a production unit so anything left over
    # (an item whose item group isn't assigned to ANY unit) can be caught below
    # instead of being silently dropped — see the fallback after this loop.
    # Build one bucket of items per production unit. Route each item by its item
    # group; items whose group is not assigned to any unit fall back to the first
    # (default) unit. Then fire exactly ONE KOT per unit, so a single order never
    # splits into two tickets for the SAME kitchen (the earlier loop + fallback
    # created a second Main-Kitchen KOT for unrouted items).
    default_unit = productions[0].name
    group_to_unit = {}
    for production in productions:
        prod_groups = frappe.get_all(
            "Production Item Groups",
            fields=["item_group"],
            filters={
                "parent": production.name,
                "parenttype": "Production Unit",
            },
        )
        for g in prod_groups:
            group_to_unit.setdefault(g.item_group, production.name)

    unit_items = {}
    for item in items:
        ig = frappe.db.get_value("Item", item["item_code"], "item_group")
        unit = group_to_unit.get(ig, default_unit)
        unit_items.setdefault(unit, []).append(item)

    for unit, u_items in unit_items.items():
        if not u_items:
            continue
        k_type = kot_type
        if not is_cancel and frappe.db.exists(
            "KOT",
            {"invoice": invoice_id, "docstatus": 1, "production": unit},
        ):
            k_type = "Order Modified"
        kot = create_kot_document(
            invoice_id, customer, restaurant_table, u_items,
            k_type, comments, pos_profile_id, unit,
            is_cancel, invoice_items,
        )
        kots_created.append(kot.name)

    return kots_created


def create_kot_document(
    invoice_id, customer, restaurant_table, items,
    kot_type, comments, pos_profile_id, production,
    is_cancel=False, invoice_items=None
):
    """Create a KOT document"""
    # The invoice may be a POS Invoice (dine-in / send-to-kitchen) or a Sales
    # Invoice (paid parcel / counter sale) — load whichever exists so a parcel
    # KOT is created instead of throwing.
    pos_invoice = _load_invoice(invoice_id)

    kot_doc = frappe.get_doc({
        "doctype": "KOT",
        "invoice": invoice_id,
        "restaurant_table": restaurant_table,
        "customer_name": customer,
        "comments": comments,
        "type": kot_type,
        "production": production,
        "branch": frappe.db.get_value("Production Unit", production, "branch"),
        "order_no": pos_invoice.get("custom_order_number", "") if pos_invoice else "",
        "is_aggregator": 1 if (pos_invoice and pos_invoice.get("order_type") == "Aggregators") else 0,
        "aggregator_id": pos_invoice.get("custom_aggregator_id", "") if pos_invoice else "",
    })

    # Get menu for course lookup
    menu = None
    if restaurant_table:
        room = frappe.db.get_value("Restaurant Table", restaurant_table, "restaurant_room")
        restaurant = frappe.db.get_value("Restaurant Table", restaurant_table, "restaurant")
        if room and restaurant:
            menu = frappe.db.get_value(
                "Menu for Room",
                {"room": room, "parent": restaurant},
                "menu"
            )

    if not menu:
        branch = frappe.db.get_value("Production Unit", production, "branch")
        menu = frappe.db.get_value("Restaurant", {"branch": branch}, "active_menu")

    # Add items to KOT
    for item in items:
        course = None
        if menu:
            course = frappe.db.get_value(
                "Menu Item",
                {"item": item["item_code"], "parent": menu},
                "course"
            )

        item_data = {
            "item": item["item_code"],
            "item_name": item["item_name"],
            "quantity": abs(int(item["qty"])),
            "comments": item.get("comments", ""),
            "course": course
        }

        if is_cancel and invoice_items:
            # Find original quantity for cancel KOT
            for inv_item in invoice_items:
                if inv_item["item_code"] == item["item_code"]:
                    item_data["cancelled_qty"] = abs(int(item["qty"]))
                    item_data["quantity"] = inv_item["qty"]
                    break

        kot_doc.append("kot_items", item_data)

    # KOTs are a system-generated side-effect of the order sync. Waiter /
    # cashier users don't hold create/submit rights on the KOT doctype, so
    # bypass permissions here (otherwise generation fails with a silent
    # PermissionError and no kitchen ticket is ever produced).
    kot_doc.flags.ignore_permissions = True
    kot_doc.insert(ignore_permissions=True)
    kot_doc.submit()

    # Recipe stock: consume raw materials the moment the dish is fired to the
    # kitchen (made), or add them back for a cancel KOT. Best-effort — wrapped so
    # a stock problem never blocks the kitchen ticket.
    try:
        from aidots_hospitality.restaurant_operations.api import recipe as _recipe
        if is_cancel:
            _recipe.restore_kot_recipe_stock(kot_doc)
        else:
            _recipe.deduct_kot_recipe_stock(kot_doc)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Recipe KOT stock hook failed")

    return kot_doc


def compare_arrays(array_1, array_2):
    """Compare two arrays and return items that are different"""
    final_array = []

    for item in array_1:
        matching = [
            x for x in array_2
            if x["item_code"] == item["item_code"] and x["qty"] == item["qty"]
        ]

        if not matching:
            same_item = [x for x in array_2 if x["item_code"] == item["item_code"]]
            for s in same_item:
                item["qty"] = int(item["qty"]) - int(s["qty"])
            final_array.append(item)

    return final_array


def get_removed_items(array_1, array_2):
    """Get items removed from array_2 compared to array_1"""
    return [
        obj for obj in array_1
        if obj["item_code"] not in [x["item_code"] for x in array_2]
    ]


@frappe.whitelist()
def get_kitchen_orders(production_unit=None, branch=None, status=None):
    """Get orders for kitchen display"""
    from aidots_hospitality.restaurant_operations.doctype.kot.kot import get_pending_kots
    return get_pending_kots(production_unit=production_unit, branch=branch)


@frappe.whitelist()
def update_kot_status(kot_name, status):
    """Update KOT status"""
    from aidots_hospitality.restaurant_operations.doctype.kot.kot import (
        mark_kot_preparing, mark_kot_ready, mark_kot_served
    )

    if status == "Preparing":
        return mark_kot_preparing(kot_name)
    elif status == "Ready":
        return mark_kot_ready(kot_name)
    elif status == "Served":
        return mark_kot_served(kot_name)
    else:
        frappe.throw(_("Invalid status: {0}").format(status))


@frappe.whitelist()
def sync_order_kot(invoice_id, customer=None, restaurant_table=None,
                   comments=None, pos_profile_id=None):
    """INCREMENTAL KOT firing. Each time an order is (re)sent to the kitchen,
    fire a NEW KOT that contains ONLY the items/quantities added since the last
    fire. Already-fired tickets keep their own status (Preparing/Ready/Served)
    and are NOT re-created, so a dish that was already prepared never reappears
    as Pending just because another item was added to the same table.

    'Already fired' = sum of KOT Item quantities across this invoice's
    non-cancelled KOTs (net of any cancelled_qty). The delta against the current
    invoice quantities is what gets fired."""
    # A udhari / credit order is a *Sales Invoice*, not a POS Invoice, and its
    # kitchen ticket (if any) was already fired when the parcel was created.
    # Skip quietly instead of raising a red "POS Invoice ... not found" at the
    # cashier when a non-POS invoice id reaches this incremental-KOT path.
    if not frappe.db.exists("POS Invoice", invoice_id):
        return {"status": "skipped", "reason": "not a POS Invoice", "kots": []}
    pos_invoice = frappe.get_doc("POS Invoice", invoice_id)
    if not pos_profile_id:
        pos_profile_id = pos_invoice.pos_profile
    if not customer:
        customer = pos_invoice.customer

    pos_profile = frappe.get_doc("POS Profile", pos_profile_id)
    branch = getattr(pos_profile, "branch", None)

    # 1) Quantities already sent to the kitchen for this invoice.
    already = {}
    fired_kots = frappe.get_all("KOT", filters={
        "invoice": invoice_id,
        "docstatus": 1,
        "order_status": ["!=", "Cancelled"],
    }, pluck="name")
    for kname in fired_kots:
        for ki in frappe.get_all("KOT Item", filters={"parent": kname},
                                 fields=["item", "quantity", "cancelled_qty"]):
            net = (ki.quantity or 0) - (ki.cancelled_qty or 0)
            if net:
                already[ki.item] = already.get(ki.item, 0) + net

    # 2) Current quantities on the invoice (the source of truth).
    current = {}
    names = {}
    comments_map = {}
    for i in pos_invoice.items:
        q = int(i.qty or 0)
        if q > 0:
            current[i.item_code] = current.get(i.item_code, 0) + q
            names[i.item_code] = i.item_name
            _cmt = (i.get("custom_comments") or "").strip()
            if _cmt:
                comments_map[i.item_code] = _cmt

    # 3) Delta = only the newly-added quantities -> fire these.
    delta_items = []
    for code, q in current.items():
        newq = q - already.get(code, 0)
        if newq > 0:
            delta_items.append({
                "item_code": code,
                "item_name": names.get(code, code),
                "qty": int(newq),
                "comments": comments_map.get(code, ""),
            })

    if not delta_items:
        return {"status": "success", "message": "0 KOT(s)", "kots": []}

    kots = process_kot_items(
        invoice_id, customer, restaurant_table, delta_items,
        comments, pos_profile_id, branch, "New Order",
    )
    return {"status": "success", "message": "%d KOT(s)" % len(kots), "kots": kots}
