import json
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate, nowtime, now_datetime


class RestaurantOrder(Document):
    pass


@frappe.whitelist()
def get_user_pos_profile():
    """Get POS Profile for current user"""
    user = frappe.session.user

    pos_profile = frappe.db.get_value(
        "POS Profile User",
        {"user": user},
        "parent"
    )

    # Fallback: in the single-shop-per-site model most users are NOT explicitly
    # linked via "POS Profile User". Use the shop's (first enabled) POS Profile
    # so the app always gets a profile — and its tax_rate — not None.
    if not pos_profile:
        pos_profile = frappe.db.get_value(
            "POS Profile", {"disabled": 0}, "name"
        ) or frappe.db.get_value("POS Profile", {}, "name")

    if pos_profile:
        profile = frappe.db.get_value(
            "POS Profile",
            pos_profile,
            ["name", "customer", "selling_price_list", "custom_default_order_type", "custom_restaurant", "custom_default_room"],
            as_dict=True
        )
        if profile:
            # Surface the shop GST rate (as a FRACTION, e.g. 0.05 for 5%) so the
            # app cart shows the same CGST+SGST the backend invoice will charge.
            # Source of truth = the POS Profile tax template the manager sets in
            # the GST screen (set_gst_settings).
            # PER-BRANCH: the cart GST = the ACTIVE outlet's own tax template,
            # so the cart shows exactly the CGST+SGST the invoice will charge
            # (the invoice uses Restaurant.default_tax_template too). Falls back
            # to the POS Profile template for retail / All-branches.
            branch_rate = None
            try:
                from aidots_hospitality.restaurant_operations.api.outlets import (
                    outlet_filter,
                )
                _r = outlet_filter()
                if _r:
                    branch_rate = _restaurant_tax_rate(_r)
            except Exception:
                branch_rate = None
            profile["tax_rate"] = (
                branch_rate if branch_rate is not None
                else _pos_profile_tax_rate(pos_profile))
        return profile

    return None


def _pos_profile_tax_rate(pos_profile_name):
    """Total GST rate on a POS Profile's tax template, as a fraction.
    The template holds CGST + SGST rows (half each); their sum is the shop GST
    percent. Returns 0.0 when no template is assigned."""
    try:
        tmpl = frappe.db.get_value("POS Profile", pos_profile_name, "taxes_and_charges")
        if not tmpl:
            return 0.0
        rows = frappe.get_all(
            "Sales Taxes and Charges",
            filters={"parent": tmpl, "parenttype": "Sales Taxes and Charges Template"},
            pluck="rate",
        )
        total = 0.0
        for r in rows:
            total += float(r or 0)
        return round(total / 100.0, 6)
    except Exception:
        return 0.0


def _restaurant_tax_rate(restaurant):
    """Total GST rate (as a fraction) on a branch's default_tax_template -- the
    SAME template the invoice uses, so the cart and the bill always agree."""
    try:
        tmpl = frappe.db.get_value(
            "Restaurant", restaurant, "default_tax_template")
        if not tmpl:
            return 0.0
        rows = frappe.get_all(
            "Sales Taxes and Charges",
            filters={"parent": tmpl,
                     "parenttype": "Sales Taxes and Charges Template"},
            pluck="rate",
        )
        return round(sum(float(r or 0) for r in rows) / 100.0, 6)
    except Exception:
        return 0.0


@frappe.whitelist()
def get_menu_items_for_order():
    """Get menu items for ordering"""
    # Get first enabled menu
    menu = frappe.db.get_value("Restaurant Menu", {"enabled": 1}, "name")

    if not menu:
        return []

    items = frappe.get_all(
        "Menu Item",
        filters={"parent": menu},
        fields=["item", "item_name", "rate", "course"],
        order_by="course asc, item_name asc"
    )

    return items


@frappe.whitelist()
def get_available_tables():
    """Get available tables for ordering"""
    tables = frappe.get_all(
        "Restaurant Table",
        filters={"status": "Available"},
        fields=["name", "restaurant", "restaurant_room", "no_of_seats"],
        order_by="restaurant_room asc, name asc"
    )

    return tables


@frappe.whitelist()
def get_order_type_settings(order_type):
    """Get Order Type settings"""
    if not order_type:
        return None

    settings = frappe.db.get_value(
        "Order Type",
        order_type,
        ["requires_table", "requires_address", "requires_customer", "requires_phone"],
        as_dict=True
    )

    return settings


@frappe.whitelist()
def get_order_invoice(table=None, invoice_no=None, order_type=None, pos_profile=None, section=None):
    """Get or create POS Invoice for an order"""

    # Handle null/None string values
    if table in [None, "", "null", "None", "undefined"]:
        table = None
    if invoice_no in [None, "", "null", "None", "undefined"]:
        invoice_no = None
    if pos_profile in [None, "", "null", "None", "undefined"]:
        pos_profile = None
    if section in [None, "", "null", "None", "undefined"]:
        section = None
    if section:
        from aidots_hospitality.restaurant_operations.api.table_split import _ensure_split_field
        _ensure_split_field()

    if table:
        # Get existing invoice for table
        if invoice_no:
            invoice_name = frappe.get_value(
                "POS Invoice",
                {"custom_restaurant_table": table, "docstatus": 0, "name": invoice_no}
            )
        elif section:
            invoice_name = frappe.get_value(
                "POS Invoice",
                {"custom_restaurant_table": table, "docstatus": 0,
                 "custom_split_group": section}
            )
        else:
            invoice_name = frappe.get_value(
                "POS Invoice",
                {"custom_restaurant_table": table, "docstatus": 0}
            )

        # Get restaurant and menu from table
        table_doc = frappe.get_doc("Restaurant Table", table)
        restaurant = table_doc.restaurant
        room = table_doc.restaurant_room

        # Get menu based on room or default
        restaurant_doc = frappe.get_doc("Restaurant", restaurant)
        if restaurant_doc.room_wise_menu:
            menu = frappe.db.get_value(
                "Menu for Room",
                {"parent": restaurant, "room": room},
                "menu"
            )
        else:
            menu = restaurant_doc.active_menu

        if invoice_name:
            invoice = frappe.get_doc("POS Invoice", invoice_name)
        else:
            invoice = frappe.new_doc("POS Invoice")
            invoice.is_pos = 1
            invoice.update_stock = 1
            invoice.custom_restaurant = restaurant
            invoice.custom_restaurant_table = table
            invoice.custom_restaurant_room = room
            if section:
                invoice.custom_split_group = section

            # Set order type
            if table_doc.is_take_away:
                invoice.custom_order_type = "Take Away"
            else:
                invoice.custom_order_type = order_type or "Dine In"

        # Set tax template and price list
        invoice.taxes_and_charges = restaurant_doc.default_tax_template
        if menu:
            invoice.selling_price_list = frappe.db.get_value(
                "Price List", {"restaurant_menu": menu, "enabled": 1}
            )

    else:
        # Non-table order (Take Away, Delivery, etc.)
        if invoice_no:
            invoice_name = frappe.get_value(
                "POS Invoice", {"docstatus": 0, "name": invoice_no}
            )
        else:
            invoice_name = None

        if invoice_name:
            invoice = frappe.get_doc("POS Invoice", invoice_name)
        else:
            invoice = frappe.new_doc("POS Invoice")
            invoice.is_pos = 1
            invoice.update_stock = 1

        # Set order type
        if order_type:
            invoice.custom_order_type = order_type
            menu = get_menu_for_order_type(order_type)
            if menu:
                invoice.selling_price_list = frappe.db.get_value(
                    "Price List", {"restaurant_menu": menu, "enabled": 1}
                )

    # Set POS Profile
    if pos_profile:
        invoice.pos_profile = pos_profile
        pos_doc = frappe.get_doc("POS Profile", pos_profile)
        if not invoice.customer and pos_doc.customer:
            invoice.customer = pos_doc.customer
        if not invoice.selling_price_list and pos_doc.selling_price_list:
            invoice.selling_price_list = pos_doc.selling_price_list

    return invoice


def get_menu_for_order_type(order_type):
    """Get menu for a specific order type"""
    user = frappe.session.user
    branch = get_user_branch(user)

    if not branch:
        return None

    restaurant = frappe.db.get_value("Restaurant", {"branch": branch}, "name")
    if not restaurant:
        return None

    restaurant_doc = frappe.get_doc("Restaurant", restaurant)

    if restaurant_doc.order_type_wise_menu:
        menu = frappe.db.get_value(
            "Restaurant Order Type Menu",
            {"parent": restaurant, "order_type": order_type},
            "menu"
        )
        if menu:
            return menu

    return restaurant_doc.active_menu


def get_user_branch(user):
    """Get branch for current user"""
    if user == "Administrator":
        return None

    # Check POS Profile for branch
    pos_profile = frappe.db.get_value(
        "POS Profile User",
        {"user": user},
        "parent"
    )

    if pos_profile:
        return frappe.db.get_value("POS Profile", pos_profile, "branch")

    return None


def _ensure_item_comment_field():
    """Lazily create POS Invoice Item.custom_comments (per-item special
    instructions). Site-agnostic self-heal so every restaurant gets it."""
    if frappe.db.has_column("POS Invoice Item", "custom_comments"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({
            "POS Invoice Item": [{
                "fieldname": "custom_comments",
                "label": "Comments",
                "fieldtype": "Small Text",
                "insert_after": "item_name",
                "translatable": 0,
            }]
        }, ignore_validate=True)
        frappe.db.commit()
    except Exception as e:
        frappe.log_error("ensure custom_comments: %s" % e, "Item Comment Field")


@frappe.whitelist()
def sync_order(
    items,
    customer,
    order_type,
    pos_profile=None,
    table=None,
    invoice=None,
    no_of_pax=1,
    comments=None,
    waiter=None,
    cashier=None,
    mobile_number=None,
    delivery_address=None,
    client_ref=None,
    skip_kot=0,
    base_items=None,
    section=None
):
    """Sync order items with POS Invoice"""

    from aidots_hospitality.tenant.licence import enforce_shop_active
    enforce_shop_active()

    items = json.loads(items) if isinstance(items, str) else items
    # base_items = the item list the CALLER had loaded (its baseline). Optional:
    # when absent, this function behaves exactly as before. When present, it lets
    # us preserve a line another device added concurrently (see below).
    if isinstance(base_items, str):
        try:
            base_items = json.loads(base_items)
        except Exception:
            base_items = None

    _ensure_item_comment_field()

    # Handle null/None string values
    if pos_profile in [None, "", "null", "None", "undefined"]:
        pos_profile = None
    if table in [None, "", "null", "None", "undefined"]:
        table = None
    if invoice in [None, "", "null", "None", "undefined"]:
        invoice = None
    if client_ref in [None, "", "null", "None", "undefined"]:
        client_ref = None
    if section in [None, "", "null", "None", "undefined"]:
        section = None

    # Idempotency: a retry of the SAME client order must reuse its invoice,
    # never create a duplicate (handles the timeout-after-commit race where the
    # first request committed but the app timed out and queued a retry).
    if not invoice and client_ref:
        _existing = frappe.db.get_value(
            "POS Invoice", {"po_no": client_ref, "docstatus": 0}, "name")
        if _existing:
            invoice = _existing

    # Get POS Profile for current user if not provided
    if not pos_profile:
        pos_profile = frappe.db.get_value("POS Profile User", {"user": frappe.session.user}, "parent")

    # Get or create invoice
    invoice_doc = get_order_invoice(table, invoice, order_type, pos_profile, section)

    # Stamp the client ref so a later retry is recognised as the same order.
    if client_ref and not invoice_doc.get("po_no"):
        invoice_doc.po_no = client_ref

    # Store previous items for KOT comparison
    past_items = []
    for item in invoice_doc.items:
        past_items.append({
            "item_code": item.item_code,
            "item_name": item.item_name,
            "qty": item.qty,
            "comments": item.get("comment", "")
        })

    # Update invoice details
    invoice_doc.customer = customer
    invoice_doc.custom_order_type = order_type
    invoice_doc.pos_profile = pos_profile
    invoice_doc.custom_no_of_pax = no_of_pax

    if comments:
        invoice_doc.custom_comments = comments
    # custom_waiter is a Link → User. Only stamp it when the waiter is a real
    # User, else a device/demo PIN id that isn't a User would raise
    # LinkValidationError and fail the WHOLE order send. A non-User waiter is
    # simply not attributed (safer than losing the order).
    if waiter and frappe.db.exists("User", waiter) and frappe.db.has_column("User", "custom_pos_role") and (frappe.db.get_value("User", waiter, "custom_pos_role") or "").strip():
        invoice_doc.custom_waiter = waiter

    # Get price list from POS Profile if not set
    if not invoice_doc.selling_price_list and pos_profile:
        invoice_doc.selling_price_list = frappe.db.get_value(
            "POS Profile", pos_profile, "selling_price_list"
        )

    price_list = invoice_doc.selling_price_list

    # Snapshot the invoice's CURRENT lines before clearing, so we can re-add any
    # that another device added concurrently (used only when base_items is sent).
    _server_lines_before = []
    for _it in invoice_doc.items:
        _server_lines_before.append({
            "item_code": _it.item_code,
            "item_name": _it.item_name,
            "qty": _it.qty,
            "rate": _it.rate,
            "custom_comments": (_it.get("custom_comments") or ""),
        })

    # Clear and add items
    invoice_doc.items = []
    for item in items:
        # Get price from rate passed or from Item Price
        item_rate = item.get("rate") or 0
        if not item_rate and price_list:
            item_rate = frappe.db.get_value(
                "Item Price",
                {"item_code": item.get("item"), "price_list": price_list},
                "price_list_rate"
            ) or 0

        _line = {
            "item_code": item.get("item"),
            "item_name": item.get("item_name"),
            "qty": item.get("qty", 1),
            "rate": item_rate,
            "price_list_rate": item_rate,
        }
        _note = (item.get("comments") or item.get("comment") or "")
        if _note and frappe.db.has_column("POS Invoice Item", "custom_comments"):
            _line["custom_comments"] = _note
        invoice_doc.append("items", _line)

    # ── Preserve lines added CONCURRENTLY by another device ──────────────────
    # When the caller sends base_items (the list IT loaded), keep any invoice
    # line that is in NEITHER the caller's baseline NOR its final items. Such a
    # line was added AFTER the caller opened the order (e.g. the QR website),
    # so a stale cart must not wipe it. A line the caller deliberately removed
    # IS in base_items, so the removal is still honoured. base_items absent
    # (None) → no preservation, i.e. exactly the previous behaviour.
    if base_items is not None:
        _has_note_col = frappe.db.has_column("POS Invoice Item", "custom_comments")

        def _key(code, note):
            return ((code or ""), (note or "").strip())

        _incoming_keys = {
            _key(it.get("item"), it.get("comments") or it.get("comment"))
            for it in items
        }
        _base_keys = {
            _key(it.get("item"), it.get("comments") or it.get("comment"))
            for it in base_items
        }
        for s in _server_lines_before:
            k = _key(s["item_code"], s["custom_comments"])
            if k in _incoming_keys or k in _base_keys:
                continue
            _pl = {
                "item_code": s["item_code"],
                "item_name": s["item_name"],
                "qty": s["qty"],
                "rate": s["rate"],
                "price_list_rate": s["rate"],
            }
            if s["custom_comments"] and _has_note_col:
                _pl["custom_comments"] = s["custom_comments"]
            invoice_doc.append("items", _pl)

    # Add default payment if new invoice
    if not invoice_doc.name and pos_profile:
        payments = frappe.get_all(
            "POS Payment Method",
            filters={"parent": pos_profile},
            fields=["mode_of_payment", "`default`"],
            order_by="`default` desc"
        )
        if payments:
            invoice_doc.append("payments", {
                "mode_of_payment": payments[0].mode_of_payment,
                "amount": 0
            })

    # Apply tax template if available
    tax_template = invoice_doc.taxes_and_charges
    if not tax_template and pos_profile:
        tax_template = frappe.db.get_value("POS Profile", pos_profile, "taxes_and_charges")
        if tax_template:
            invoice_doc.taxes_and_charges = tax_template

    if tax_template and not invoice_doc.taxes:
        try:
            template = frappe.get_doc("Sales Taxes and Charges Template", tax_template)
            for tax in template.taxes:
                invoice_doc.append("taxes", {
                    "charge_type": tax.charge_type,
                    "account_head": tax.account_head,
                    "description": tax.description,
                    "rate": tax.rate,
                })
        except Exception:
            pass

    invoice_doc.save()

    # Update table status
    if table:
        frappe.db.set_value(
            "Restaurant Table",
            table,
            {
                "status": "Occupied",
                "current_invoice": invoice_doc.name,
                "occupied": 1
            }
        )

    # Generate KOT: keep ONE active ticket per order that mirrors the invoice,
    # so the kitchen total always equals the order (no duplicate/stale tickets).
    # skip_kot=1 creates the invoice WITHOUT a KOT (pay-first takeaway fires the
    # KOT only AFTER payment, via a later sync_order_kot call).
    from frappe.utils import cint as _cint
    if not _cint(skip_kot):
        try:
            from aidots_hospitality.restaurant_operations.api.kot import sync_order_kot
            sync_order_kot(
                invoice_id=invoice_doc.name,
                customer=customer,
                restaurant_table=table,
                comments=comments,
                pos_profile_id=pos_profile,
            )
        except Exception as e:
            frappe.log_error(f"KOT Sync Error: {str(e)}", "KOT Error")

    return invoice_doc.as_dict()


@frappe.whitelist()
def get_tables_for_order(room=None, branch=None):
    """Get tables with their current status for order selection"""
    filters = {"status": ["in", ["Available", "Occupied"]]}

    if room:
        filters["restaurant_room"] = room
    if branch:
        filters["branch"] = branch

    tables = frappe.get_all(
        "Restaurant Table",
        filters=filters,
        fields=[
            "name", "table_number", "restaurant_room", "status",
            "current_invoice", "seating_capacity", "is_take_away"
        ],
        order_by="table_number asc"
    )

    # Add order details for occupied tables
    for table in tables:
        if table.current_invoice:
            invoice = frappe.get_doc("POS Invoice", table.current_invoice)
            table["customer"] = invoice.customer
            table["grand_total"] = invoice.grand_total
            table["items_count"] = int(sum((i.qty or 0) for i in invoice.items))

    return tables


@frappe.whitelist()
def table_transfer(from_table, to_table, invoice):
    """Transfer order from one table to another"""
    from_table_doc = frappe.get_doc("Restaurant Table", from_table)
    to_table_doc = frappe.get_doc("Restaurant Table", to_table)
    pos_invoice = frappe.get_doc("POS Invoice", invoice)

    # Validate same room
    if from_table_doc.restaurant_room != to_table_doc.restaurant_room:
        frappe.throw(_("Table transfer between different rooms is not allowed"))

    # Check if target table is available
    if to_table_doc.status == "Occupied":
        frappe.throw(_("Table {0} is already occupied").format(to_table))

    # Update table statuses
    frappe.db.set_value(
        "Restaurant Table", to_table,
        {"status": "Occupied", "current_invoice": invoice, "occupied": 1}
    )
    frappe.db.set_value(
        "Restaurant Table", from_table,
        {"status": "Available", "current_invoice": None, "occupied": 0}
    )

    # Update invoice
    pos_invoice.custom_restaurant_table = to_table
    pos_invoice.custom_restaurant_room = to_table_doc.restaurant_room
    pos_invoice.save()

    # Update KOTs
    frappe.db.sql("""
        UPDATE `tabKOT`
        SET restaurant_table = %s
        WHERE invoice = %s AND docstatus = 1
    """, (to_table, invoice))

    frappe.db.commit()

    return {"status": "success", "message": f"Order transferred to {to_table}"}


def _require_billing_role():
    """Owner, Manager, Cashier AND Waiter may settle payment / void a bill — a
    waiter runs the whole table in small cafes, so they bill too. Only Kitchen
    and other non-service staff are blocked at the API, not just the UI."""
    from aidots_hospitality.retail_operations.api.staff_users import (
        _is_owner, _pos_role_of, _MANAGER_KEYS)
    if _is_owner():
        return
    role = (_pos_role_of(frappe.session.user) or "").strip().lower()
    if role in _MANAGER_KEYS or role in ("cashier", "waiter", "salesman"):
        return
    frappe.throw(_("You don't have permission to settle or void a bill."),
                 frappe.PermissionError)


@frappe.whitelist()
def cancel_order(invoice, reason=None):
    _require_billing_role()
    """Cancel an order"""
    pos_invoice = frappe.get_doc("POS Invoice", invoice)
    table = pos_invoice.custom_restaurant_table

    # Step 1: Cancel and delete related KOTs
    kot_list = frappe.get_all(
        "KOT",
        filters={"invoice": invoice},
        fields=["name", "docstatus"]
    )
    for kot in kot_list:
        try:
            if kot.docstatus == 1:
                kot_doc = frappe.get_doc("KOT", kot.name)
                kot_doc.flags.ignore_links = True
                kot_doc.flags.ignore_permissions = True
                kot_doc.cancel()
            # Delete after cancel (or directly if draft/already cancelled)
            frappe.delete_doc("KOT", kot.name, force=True, ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"KOT ORM delete failed for {kot.name}: {str(e)}", "Cancel Order")
            # Fallback: direct SQL delete
            try:
                frappe.db.sql("DELETE FROM `tabKOT Item` WHERE parent=%s", kot.name)
                frappe.db.sql("DELETE FROM `tabKOT` WHERE name=%s", kot.name)
            except Exception as e2:
                frappe.log_error(f"KOT SQL delete failed for {kot.name}: {str(e2)}", "Cancel Order")

    # Step 2: Cancel or delete POS Invoice
    try:
        if pos_invoice.docstatus == 0:
            frappe.delete_doc("POS Invoice", invoice, force=True)
        else:
            pos_invoice.flags.ignore_links = True
            pos_invoice.cancel()
    except Exception as e:
        frappe.log_error(f"Invoice cancel/delete failed for {invoice}: {str(e)}", "Cancel Order")

    # Step 3: Free up table (always runs even if above steps had errors)
    if table:
        frappe.db.set_value(
            "Restaurant Table",
            table,
            {"status": "Available", "current_invoice": None, "occupied": 0}
        )

    frappe.db.commit()

    return {"status": "success", "message": "Order cancelled"}


def _collect_credit_payment(invoice, payments):
    """Collect the outstanding of a credit (udhari) Sales Invoice via a Payment
    Entry. A udhari takeaway order lives as a submitted Sales Invoice, not a POS
    Invoice, so "paying" it from the strip means collecting the customer's credit
    rather than running the POS-Invoice payment path (which 404s on its name)."""
    from frappe.utils import flt, nowdate
    si = frappe.get_doc("Sales Invoice", invoice)
    if flt(si.outstanding_amount) <= 0:
        return {"status": "success", "invoice": si.name,
                "grand_total": si.grand_total, "already_paid": True}
    amount = sum(flt(p.get("amount")) for p in payments) if payments else 0
    if amount <= 0:
        amount = flt(si.outstanding_amount)
    amount = min(amount, flt(si.outstanding_amount))
    mode = (payments[0].get("mode_of_payment") if payments else None) or "Cash"

    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry("Sales Invoice", si.name, party_amount=amount)
    pe.mode_of_payment = mode
    # Resolve the mode-of-payment's default account for this company so the
    # Payment Entry's paid_to is a real cash/bank account.
    acc = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode, "company": si.company}, "default_account")
    if acc:
        pe.paid_to = acc
    pe.reference_no = pe.reference_no or si.name
    pe.reference_date = pe.reference_date or nowdate()
    pe.insert(ignore_permissions=True)
    pe.submit()
    frappe.db.commit()
    si.reload()
    return {"status": "success", "invoice": si.name,
            "grand_total": si.grand_total,
            "outstanding": si.outstanding_amount}


@frappe.whitelist()
def make_payment(invoice, payments, additional_discount=None, tip_amount=None):
    """Submit invoice with payment"""
    _require_billing_role()
    from aidots_hospitality.tenant.licence import enforce_shop_active
    enforce_shop_active()
    payments = json.loads(payments) if isinstance(payments, str) else payments

    # A udhari / credit order is a submitted Sales Invoice, not a POS Invoice;
    # collect its outstanding credit instead of crashing on the POS path.
    if not frappe.db.exists("POS Invoice", invoice) and frappe.db.exists("Sales Invoice", invoice):
        return _collect_credit_payment(invoice, payments)

    pos_invoice = frappe.get_doc("POS Invoice", invoice)

    # IDEMPOTENCY: if this invoice is already submitted, the payment already
    # went through (a timeout-after-commit retry from the offline queue, or a
    # double-fire). Return success WITHOUT re-applying so we never double-settle.
    if pos_invoice.docstatus == 1:
        return {
            "status": "success",
            "invoice": pos_invoice.name,
            "grand_total": pos_invoice.grand_total,
            "already_paid": True,
        }

    if additional_discount:
        pos_invoice.additional_discount_percentage = additional_discount

    # Tip is payable to staff; recorded on the invoice, not part of the bill.
    if tip_amount:
        pos_invoice.custom_tip_amount = frappe.utils.flt(tip_amount)

    # Clear existing payments and add new ones
    pos_invoice.payments = []
    for payment in payments:
        pos_invoice.append("payments", {
            "mode_of_payment": payment.get("mode_of_payment"),
            "amount": payment.get("amount")
        })

    # Disable stock validation for restaurant orders (food is made to order)
    pos_invoice.update_stock = 0
    pos_invoice.validate_stock_availablility = lambda: None

    pos_invoice.calculate_taxes_and_totals()

    # Rounding safety net: if the tendered amount is short of the invoice total
    # by only a sub-rupee rounding gap (e.g. app sent 7633.50 but ERPNext rounds
    # to 7634), top up the last payment line so a round-off difference can never
    # trip ERPNext's "Partial Payment in POS Invoice is not allowed" validation.
    # Only triggers for a gap under Re.1 — a genuine partial payment is untouched.
    from frappe.utils import flt as _flt
    _inv_total = _flt(pos_invoice.rounded_total) or _flt(pos_invoice.grand_total)
    _paid = sum(_flt(p.amount) for p in pos_invoice.payments)
    _gap = _flt(_inv_total - _paid, 2)
    if pos_invoice.payments and 0 < _gap < 1:
        pos_invoice.payments[-1].amount = _flt(pos_invoice.payments[-1].amount + _gap, 2)
        pos_invoice.calculate_taxes_and_totals()

    pos_invoice.save()
    pos_invoice.submit()

    # Free up table
    if pos_invoice.custom_restaurant_table:
        frappe.db.set_value(
            "Restaurant Table",
            pos_invoice.custom_restaurant_table,
            {"status": "Available", "current_invoice": None, "occupied": 0}
        )

    frappe.db.commit()

    return {
        "status": "success",
        "invoice": pos_invoice.name,
        "grand_total": pos_invoice.grand_total
    }


@frappe.whitelist()
def get_payment_methods(pos_profile=None):
    """Get payment methods from POS Profile with UPI ID"""
    if not pos_profile:
        pos_profile = frappe.db.get_value(
            "POS Profile User",
            {"user": frappe.session.user, "default": 1},
            "parent"
        )
    if not pos_profile:
        pos_profile = frappe.db.get_value("POS Profile", {"disabled": 0}, "name")

    if not pos_profile:
        return []

    # Get UPI ID from POS Profile custom field
    upi_id = frappe.db.get_value("POS Profile", pos_profile, "custom_upi_id") or ""

    methods = frappe.get_all(
        "POS Payment Method",
        filters={"parent": pos_profile},
        fields=["mode_of_payment", "`default`"],
        order_by="`default` desc"
    )

    result = []
    for m in methods:
        mode = m.mode_of_payment
        mode_type = frappe.db.get_value("Mode of Payment", mode, "type") or "Cash"
        entry = {
            "mode_of_payment": mode,
            "type": mode_type,
            "default": m.get("default", 0)
        }
        # Attach UPI ID if this is a UPI-type method
        if "upi" in mode.lower():
            entry["upi_id"] = upi_id
        result.append(entry)

    return result


@frappe.whitelist()
def setup_gst(rate=5, pos_profile=None):
    """Auto-setup GST tax template and link to POS Profile"""
    # Get company
    company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        frappe.throw(_("No default company found"))

    template_name = f"GST {rate}% - {frappe.db.get_value('Company', company, 'abbr')}"

    # Check if template already exists
    if frappe.db.exists("Sales Taxes and Charges Template", template_name):
        template = template_name
    else:
        # Find or create tax account
        abbr = frappe.db.get_value("Company", company, "abbr")
        tax_account = frappe.db.get_value(
            "Account",
            {"account_type": "Tax", "company": company, "is_group": 0},
            "name"
        )

        if not tax_account:
            # Create tax account under Duties and Taxes
            parent = frappe.db.get_value(
                "Account",
                {"account_name": "Duties and Taxes", "company": company, "is_group": 1},
                "name"
            )
            if not parent:
                frappe.throw(_("Could not find 'Duties and Taxes' account group. Please create a tax account manually."))

            tax_acc = frappe.get_doc({
                "doctype": "Account",
                "account_name": f"Output Tax GST",
                "parent_account": parent,
                "company": company,
                "account_type": "Tax",
            })
            tax_acc.insert(ignore_permissions=True)
            tax_account = tax_acc.name

        # Create tax template
        tmpl = frappe.get_doc({
            "doctype": "Sales Taxes and Charges Template",
            "title": f"GST {rate}%",
            "company": company,
            "taxes": [{
                "charge_type": "On Net Total",
                "account_head": tax_account,
                "description": f"GST @ {rate}%",
                "rate": rate,
            }]
        })
        tmpl.insert(ignore_permissions=True)
        template = tmpl.name

    # Link to POS Profile if provided
    if not pos_profile:
        pos_profile = frappe.db.get_value("POS Profile User", {"user": frappe.session.user}, "parent")

    if pos_profile:
        frappe.db.set_value("POS Profile", pos_profile, "taxes_and_charges", template)

    frappe.db.commit()

    return {
        "status": "success",
        "template": template,
        "pos_profile": pos_profile,
        "message": f"GST {rate}% template created and linked to POS Profile"
    }


@frappe.whitelist()
def settle_order_on_credit(invoice, customer, paid_amount=0, mode_of_payment="Cash", client_ref=None, mobile=None):
    _require_billing_role()
    """Settle a table order on UDHARI (credit / pay-later).

    Converts the table's draft POS Invoice into a submitted *regular* Sales
    Invoice (is_pos=0) that carries the outstanding, tied to a real customer,
    then frees the table and closes its KOT. `paid_amount` > 0 records a part
    payment now and leaves the rest as udhari. The items + tax rows are copied
    from the POS Invoice so the udhari amount exactly equals the bill the
    customer saw. Feeds the SAME khata system as retail (get_khata_customers /
    get_customer_ledger / record_khata_payment)."""
    from frappe.utils import flt
    customer = (customer or "").strip()
    mobile = (mobile or "").strip()
    if not customer or customer == "Walk-In Customer":
        frappe.throw("Enter a customer name to give udhari (credit).")
    # Find-or-create: accept an existing Customer id/name, else match by
    # customer_name or mobile, else create a new Customer for the khata.
    if not frappe.db.exists("Customer", customer):
        # Per-branch customers: match only within THIS branch (same name at
        # another branch is a separate customer). Tag the new one with the branch.
        _cb = None
        if frappe.db.has_column("Customer", "custom_restaurant"):
            try:
                from aidots_hospitality.restaurant_operations.api.outlets import (
                    outlet_filter as _of,
                )
                _cb = _of()
            except Exception:
                _cb = None
        _bf = {"custom_restaurant": _cb} if _cb else {}
        match = frappe.db.get_value(
            "Customer", dict(_bf, customer_name=customer), "name")
        if not match and mobile:
            match = frappe.db.get_value(
                "Customer", dict(_bf, mobile_no=mobile), "name")
        if match:
            customer = match
        else:
            c = frappe.new_doc("Customer")
            c.customer_name = customer
            if mobile:
                c.mobile_no = mobile
            if _cb:
                c.custom_restaurant = _cb
            c.flags.ignore_permissions = True
            c.insert(ignore_permissions=True)
            customer = c.name

    # Idempotency keyed on the app-supplied client_ref (a retry of the SAME
    # settle returns the existing credit sale). We do NOT key on the POS Invoice
    # name -- those are reused after a draft is deleted, which would wrongly
    # short-circuit the next udhari order.
    client_ref = (client_ref or "").strip() or None
    if client_ref:
        existing = frappe.db.get_value(
            "Sales Invoice", {"po_no": client_ref, "docstatus": 1}, "name")
        if existing:
            si = frappe.get_doc("Sales Invoice", existing)
            return {"status": "success", "credit_invoice": si.name,
                    "grand_total": si.grand_total,
                    "outstanding": si.outstanding_amount, "already": True}

    if not frappe.db.exists("POS Invoice", invoice):
        frappe.throw("Order not found: {0}".format(invoice))
    pos = frappe.get_doc("POS Invoice", invoice)
    if pos.docstatus != 0:
        frappe.throw("This order is already settled.")
    if not pos.items:
        frappe.throw("Add items to the order before giving udhari.")

    items = []
    for it in pos.items:
        items.append({"item_code": it.item_code, "item_name": it.item_name,
                      "qty": it.qty, "rate": it.rate})

    doc = {
        "doctype": "Sales Invoice",
        "customer": customer,
        "company": pos.company,
        "pos_profile": pos.pos_profile,
        "is_pos": 0,                 # regular invoice -> can carry outstanding
        "update_stock": 0,           # restaurant dishes are non-stock
        "ignore_pricing_rule": 1,
        "items": items,
        # Tag the branch so the udhari shows in THIS branch's khata only.
        "custom_restaurant": pos.get("custom_restaurant"),
    }
    if pos.get("selling_price_list"):
        doc["selling_price_list"] = pos.selling_price_list
    if client_ref:
        doc["po_no"] = client_ref   # idempotency token for offline/retry
    # Copy the exact tax rows so the udhari total == the restaurant bill.
    if pos.taxes:
        doc["taxes"] = []
        for t in pos.taxes:
            doc["taxes"].append({
                "charge_type": t.charge_type,
                "account_head": t.account_head,
                "description": t.description,
                "rate": t.rate,
                "included_in_print_rate": t.get("included_in_print_rate") or 0,
            })

    si = frappe.get_doc(doc)
    si.validate_stock_availablility = lambda: None
    si.insert(ignore_permissions=True)
    si.submit()
    frappe.db.commit()

    # Optional part payment now; the rest stays as udhari.
    paid = flt(paid_amount)
    if paid > 0:
        from aidots_hospitality.retail_operations.api.khata import record_khata_payment
        try:
            record_khata_payment(customer, paid, mode_of_payment=mode_of_payment,
                                 company=pos.company)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "udhari part payment failed")

    # Free the table + close the KOT + remove the now-replaced draft POS Invoice.
    table = pos.custom_restaurant_table
    for k in frappe.get_all("KOT", filters={"invoice": invoice},
                            fields=["name", "docstatus"]):
        try:
            kd = frappe.get_doc("KOT", k["name"])
            if kd.docstatus == 1:
                kd.flags.ignore_permissions = True
                kd.cancel()
            frappe.delete_doc("KOT", k["name"], force=1, ignore_permissions=True)
        except Exception:
            pass
    try:
        frappe.delete_doc("POS Invoice", invoice, force=1, ignore_permissions=True)
    except Exception:
        pass
    if table:
        frappe.db.set_value("Restaurant Table", table,
                            {"status": "Available", "current_invoice": None,
                             "occupied": 0})
    frappe.db.commit()

    si.reload()
    return {"status": "success", "credit_invoice": si.name,
            "grand_total": si.grand_total, "outstanding": si.outstanding_amount,
            "paid_now": paid}
