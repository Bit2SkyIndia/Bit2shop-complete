import frappe
from frappe import _


def _ensure_table_label_field():
    """Create the per-branch display label on Restaurant Table once, so two
    branches can EACH have their own 'T-4' (unique docname, shared label)."""
    if not frappe.db.has_column("Restaurant Table", "custom_table_label"):
        from frappe.custom.doctype.custom_field.custom_field import create_custom_field
        create_custom_field("Restaurant Table", {
            "fieldname": "custom_table_label",
            "label": "Table Label",
            "fieldtype": "Data",
            "insert_after": "restaurant",
            "no_copy": 1,
        })
        frappe.db.commit()


@frappe.whitelist()
def get_tables(room=None, restaurant=None, branch=None):
    """Get all tables with their current status"""
    filters = {}

    if room:
        filters["restaurant_room"] = room
    if restaurant:
        filters["restaurant"] = restaurant
    if branch:
        filters["branch"] = branch

    tables = frappe.get_all(
        "Restaurant Table",
        filters=filters,
        fields=([
            "name", "restaurant_room", "restaurant",
            "no_of_seats", "minimum_seating", "status",
            "current_invoice", "is_take_away", "branch",
        ] + (["custom_table_label"]
             if frappe.db.has_column("Restaurant Table", "custom_table_label")
             else [])),
        order_by="name asc"
    )

    # OPEN (docstatus 0) invoices for these tables. A split table has SEVERAL
    # open section invoices, not just current_invoice, so sum per table and point
    # current_invoice at the first open section. A paid/cancelled invoice is not
    # "open" -- but the table may still be OCCUPIED via its KOT.
    table_names = [t.name for t in tables]
    open_by_table = {}
    open_invoices = set()
    qty_by_inv = {}
    if table_names:
        _orows = frappe.get_all(
            "POS Invoice",
            filters={"custom_restaurant_table": ["in", table_names], "docstatus": 0},
            fields=["name", "custom_restaurant_table", "grand_total", "creation"],
            order_by="creation asc")
        for r in _orows:
            open_invoices.add(r.name)
            d = open_by_table.setdefault(r.custom_restaurant_table,
                {"total": 0, "invs": [], "creation": None})
            d["total"] += (r.grand_total or 0)
            d["invs"].append(r.name)
            if d["creation"] is None:
                d["creation"] = r.creation
        if open_invoices:
            for q in frappe.db.sql(
                "SELECT parent, SUM(qty) AS qty FROM `tabPOS Invoice Item` "
                "WHERE parent IN %(n)s GROUP BY parent",
                {"n": list(open_invoices)}, as_dict=True):
                qty_by_inv[q.parent] = q.qty

    # Un-served KOTs grouped BY TABLE -- independent of current_invoice, which
    # payment can clear. A table with any un-served ticket stays OCCUPIED even
    # after the bill is paid: the guest is seated waiting for the food. The table
    # frees only once the food is Served (no un-served KOT left).
    kot_by_table = {}
    if table_names:
        kot_rows = frappe.db.sql("""
            SELECT restaurant_table, invoice, order_status, COUNT(*) as cnt
            FROM `tabKOT`
            WHERE restaurant_table IN %(tables)s
              AND order_status NOT IN ('Served', 'Cancelled')
            GROUP BY restaurant_table, invoice, order_status
        """, {"tables": table_names}, as_dict=True)
        for row in kot_rows:
            d = kot_by_table.setdefault(row.restaurant_table, {
                "kot_pending": 0, "kot_preparing": 0, "kot_ready": 0, "invoice": None,
            })
            if row.invoice:
                d["invoice"] = row.invoice
            if row.order_status == "Ready For Prepare":
                d["kot_pending"] = row.cnt
            elif row.order_status == "Preparing":
                d["kot_preparing"] = row.cnt
            elif row.order_status == "Ready":
                d["kot_ready"] = row.cnt

    # Resolve a waiter's User id to a friendly name once each.
    _wname_cache = {}
    _is_waiter_cache = {}

    def _is_real_waiter(uid):
        # The OWNER / registration account has no custom_pos_role (the same signal
        # the Staff screen uses to badge "Owner"). Orders fall back to it when no
        # PIN waiter is clocked in on the device, which wrongly showed the SHOP
        # name as the table's waiter. Only a user WITH a role is a real waiter
        # worth badging; the owner reads as "no waiter" -> tile shows "Assign waiter".
        if not uid:
            return False
        if uid in _is_waiter_cache:
            return _is_waiter_cache[uid]
        role = frappe.db.get_value("User", uid, "custom_pos_role")
        ok = bool(role and str(role).strip())
        _is_waiter_cache[uid] = ok
        return ok

    def _waiter_name(uid):
        if not uid:
            return None
        if uid in _wname_cache:
            return _wname_cache[uid]
        nm = frappe.db.get_value("User", uid, "full_name") or uid.split("@")[0]
        _wname_cache[uid] = nm
        return nm

    _has_section_col = frappe.db.has_column("Restaurant Table", "custom_section_waiter")
    for table in tables:
        kt = kot_by_table.get(table.name)
        has_unserved_kot = bool(kt) and (
            kt["kot_pending"] + kt["kot_preparing"] + kt["kot_ready"]) > 0
        ot = open_by_table.get(table.name)
        has_open_order = bool(ot)

        if has_open_order or has_unserved_kot:
            # OCCUPIED. The table's BILL is its OPEN DRAFT invoices. A PAID
            # invoice means that section's bill was already settled (food may
            # still be cooking): it is never reported as billable — reporting it
            # showed a paid amount as "due" and let "add items" re-bill paid items.
            if ot:
                # Point at the FIRST open section so opening the table never lands
                # on an already-paid one.
                inv_id = ot["invs"][0]
            else:
                inv_id = None
                if kt:
                    kot_inv = kt.get("invoice")
                    if kot_inv in open_invoices:
                        inv_id = kot_inv

            table["status"] = "Occupied"
            table["current_invoice"] = inv_id

            if ot:
                # Sum of ALL open sections = the table's total outstanding.
                table["grand_total"] = ot["total"]
                table["open_sections"] = len(ot["invs"])
                if ot["creation"]:
                    table["occupied_since"] = str(ot["creation"])
                table["items_count"] = int(
                    sum(qty_by_inv.get(n, 0) for n in ot["invs"]))
            else:
                # Occupied (un-served KOT) but the bill is already settled → no due.
                table["grand_total"] = 0
                table["open_sections"] = 0
                table["items_count"] = 0

            table["kot_pending"] = kt.get("kot_pending", 0) if kt else 0
            table["kot_preparing"] = kt.get("kot_preparing", 0) if kt else 0
            table["kot_ready"] = kt.get("kot_ready", 0) if kt else 0

            # Who is serving this table? Read the waiter off its live invoice
            # (an open draft, else the KOT's / last invoice, so a paid-but-still-
            # cooking table still shows its waiter). Drives the tile's initials
            # badge and the "Waiter Orders" view.
            waiter_inv = inv_id or (kt.get("invoice") if kt else None) or table.current_invoice
            if waiter_inv:
                w = frappe.db.get_value("POS Invoice", waiter_inv, "custom_waiter")
                if w and _is_real_waiter(w):
                    table["waiter"] = w
                    table["waiter_name"] = _waiter_name(w)
            # No real waiter on the bill -> fall back to the table's standing
            # SECTION waiter so the tile shows who is responsible (e.g. a QR
            # self-order on a sectioned table, or an owner-attributed order whose
            # owner we hide).
            if not table.get("waiter") and _has_section_col:
                sw = frappe.db.get_value("Restaurant Table", table.name,
                                         "custom_section_waiter")
                if sw and _is_real_waiter(sw):
                    table["waiter"] = sw
                    table["waiter_name"] = _waiter_name(sw)
        else:
            # No live order and no un-served ticket -> FREE (self-heal).
            table["status"] = "Available"
            table["current_invoice"] = None
            table["kot_pending"] = 0
            table["kot_preparing"] = 0
            table["kot_ready"] = 0
            table["waiter"] = None
            table["waiter_name"] = None

    return tables


@frappe.whitelist()
def get_table_status(table_name):
    """Get detailed status of a specific table"""
    table = frappe.get_doc("Restaurant Table", table_name)

    result = {
        "name": table.name,
        "status": table.status,
        "current_invoice": table.current_invoice,
        "no_of_seats": table.no_of_seats,
        "minimum_seating": table.minimum_seating,
        "room": table.restaurant_room,
        "restaurant": table.restaurant
    }

    # If table is occupied, get current order details
    if table.current_invoice and table.status == "Occupied":
        invoice = frappe.get_doc("POS Invoice", table.current_invoice)
        result["order"] = {
            "invoice": invoice.name,
            "customer": invoice.customer,
            "grand_total": invoice.grand_total,
            "items_count": int(sum((i.qty or 0) for i in invoice.items)),
            "posting_time": str(invoice.posting_time)
        }

    return result


@frappe.whitelist()
def update_table_status(table_name, status, invoice=None):
    """Update table status"""
    table = frappe.get_doc("Restaurant Table", table_name)
    table.status = status

    if status == "Available":
        table.current_invoice = None
        # Freeing a table drops its "I've got it" claim, so a later guest who
        # re-uses the table doesn't inherit the previous waiter as owner.
        if frappe.db.has_column("Restaurant Table", "custom_claimed_by"):
            table.custom_claimed_by = None
            table.custom_claimed_at = None
    elif invoice:
        table.current_invoice = invoice

    table.save(ignore_permissions=True)
    frappe.db.commit()

    # Publish realtime update
    frappe.publish_realtime(
        f"table_status_{table.branch}",
        {
            "table": table_name,
            "status": status,
            "invoice": invoice
        }
    )

    return {"status": "success", "message": f"Table {table_name} updated to {status}"}


@frappe.whitelist()
def get_rooms(restaurant=None, branch=None):
    """Rooms for a restaurant (branch). Restaurant Room has no `restaurant`
    column, so when scoping to one outlet we keep the rooms that hold that
    outlet's tables, plus its own default "<outlet> Hall" (so a brand-new
    branch with no tables yet still shows its hall). restaurant=None => all."""
    filters = {}

    if branch:
        filters["branch"] = branch

    rooms = frappe.get_all(
        "Restaurant Room",
        filters=filters,
        fields=["name", "branch", "room_type"],
        order_by="name asc"
    )

    if restaurant:
        with_tables = set(frappe.get_all(
            "Restaurant Table", filters={"restaurant": restaurant},
            pluck="restaurant_room", distinct=True) or [])
        default_room = restaurant + " Hall"
        kept = []
        for room in rooms:
            if room.name in with_tables or room.name == default_room:
                kept.append(room)
        rooms = kept

    # Get table count for each room
    for room in rooms:
        room["table_count"] = frappe.db.count(
            "Restaurant Table",
            filters={"restaurant_room": room.name}
        )
        room["available_tables"] = frappe.db.count(
            "Restaurant Table",
            filters={"restaurant_room": room.name, "status": "Available"}
        )

    return rooms


def _current_restaurant():
    """The ACTIVE outlet for this session (owner-switchable), else the restaurant
    the logged-in user's POS Profile is scoped to (multi-restaurant on a shared
    site). Prefers a profile that names a restaurant."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import current_outlet_for_write
        a = current_outlet_for_write()
        if a:
            return a
    except Exception:
        pass
    user = frappe.session.user
    for pr in frappe.get_all("POS Profile User", filters={"user": user},
                             fields=["parent"]):
        r = frappe.db.get_value("POS Profile", pr["parent"], "custom_restaurant")
        if r:
            return r
    from aidots_hospitality.restaurant_operations.api.outlets import _main_outlet
    return _main_outlet() \
        or frappe.db.get_value(
            "Restaurant", {"active_menu": ["not in", ["", None]]}, "name") \
        or frappe.db.get_value("Restaurant", {}, "name")


@frappe.whitelist()
def get_shop_tables(room=None):
    """Tables for the LOGGED-IN user's restaurant only (scoped). On a shared
    multi-restaurant site this stops one shop seeing another's tables."""
    from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
    return get_tables(room=room, restaurant=outlet_filter())


@frappe.whitelist()
def get_shop_rooms():
    """Rooms for the LOGGED-IN user's restaurant only (scoped)."""
    from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
    return get_rooms(restaurant=outlet_filter())


@frappe.whitelist()
def add_shop_table(table_name=None, seats=4, room=None):
    """Add a new Restaurant Table to the LOGGED-IN user's restaurant. Auto-picks
    the next T-N name and the restaurant's room when not supplied. Elevated write
    so shop users can add tables from the app."""
    restaurant = _current_restaurant()
    if not restaurant:
        frappe.throw("No restaurant found for this shop")
    try:
        seats = int(seats or 4)
    except (TypeError, ValueError):
        seats = 4
    if seats < 1:
        seats = 1

    branch = frappe.db.get_value("Restaurant", restaurant, "branch")         or frappe.db.get_value("Branch", {}, "name")

    room = (room or "").strip() or None
    if not room:
        # Prefer a room this branch already uses; else the branch's own
        # "<name> Hall" (Restaurant Room has no `restaurant` column to query).
        room = frappe.db.get_value(
            "Restaurant Table", {"restaurant": restaurant}, "restaurant_room") \
            or (restaurant + " Hall")
    if not frappe.db.exists("Restaurant Room", room):
        try:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room, "room_name": room,
                "branch": branch, "restaurant": restaurant,
            }).insert(ignore_permissions=True)
        except Exception:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room, "branch": branch,
            }).insert(ignore_permissions=True)

    import re as _re
    _ensure_table_label_field()
    label = (table_name or "").strip()
    if not label:
        rows = frappe.get_all(
            "Restaurant Table", filters={"restaurant": restaurant},
            fields=["name", "custom_table_label"])
        nums = []
        for t in rows:
            txt = (t.get("custom_table_label") or t.get("name") or "")
            m = _re.search(r"(\d+)", txt)
            if m:
                nums.append(int(m.group(1)))
        n = (max(nums) + 1) if nums else 1
        label = "T-%d" % n
    # Per-branch uniqueness: the SAME label may exist on ANOTHER branch, but not
    # twice in THIS branch.
    dup = frappe.db.exists(
        "Restaurant Table",
        {"restaurant": restaurant, "custom_table_label": label}) \
        or frappe.db.exists(
            "Restaurant Table", {"restaurant": restaurant, "name": label})
    if dup:
        frappe.throw(
            "Table '{0}' already exists in this branch".format(label))
    # Globally-unique docname: the clean label when free, else suffixed with the
    # branch's invoice prefix so two branches can both keep e.g. "T-4".
    prefix = _re.sub(
        r"[^A-Za-z0-9]", "",
        (frappe.db.get_value("Restaurant", restaurant,
                             "invoice_series_prefix") or "")).upper() or "BR"
    docname = label
    if frappe.db.exists("Restaurant Table", docname):
        docname = "%s-%s" % (label, prefix)
        k = 1
        while frappe.db.exists("Restaurant Table", docname):
            k += 1
            docname = "%s-%s-%d" % (label, prefix, k)

    frappe.get_doc({
        "doctype": "Restaurant Table", "name": docname,
        "restaurant": restaurant, "restaurant_room": room,
        "no_of_seats": seats, "status": "Available",
        "branch": branch, "custom_table_label": label,
    }).insert(ignore_permissions=True)
    frappe.db.commit()
    return {"name": docname, "label": label, "room": room, "seats": seats,
            "restaurant": restaurant}


@frappe.whitelist()
def delete_shop_table(table_name=None):
    """Delete a Restaurant Table from the LOGGED-IN user's restaurant (scoped).
    Refuses to delete a table that is occupied or has a running bill - settle &
    release it first. Elevated delete so shop users can remove tables."""
    restaurant = _current_restaurant()
    if not restaurant:
        frappe.throw("No restaurant found for this shop")
    name = (table_name or "").strip()
    if not name or not frappe.db.exists("Restaurant Table", name):
        frappe.throw("Table '{0}' not found".format(name or ""))
    owner = frappe.db.get_value("Restaurant Table", name, "restaurant")
    if owner and owner != restaurant:
        frappe.throw("You can only delete your own restaurant's tables")
    status, invoice = frappe.db.get_value(
        "Restaurant Table", name, ["status", "current_invoice"])
    if status == "Occupied" or invoice:
        frappe.throw(
            "Cannot delete '{0}' - it is in use. Pay & release it first.".format(name))
    frappe.delete_doc("Restaurant Table", name, ignore_permissions=True, force=True)
    frappe.db.commit()
    return {"deleted": name, "restaurant": restaurant}


@frappe.whitelist()
def set_shop_table_room(table_name=None, room=None):
    """Move an existing table to a different zone (Restaurant Room). Creates the
    room if it doesn't exist yet, so staff can organise tables into zones
    (Main Hall, Garden, AC Hall...) and the Zones filter becomes useful."""
    if not table_name:
        frappe.throw("table_name required")
    room = (room or "").strip()
    if not room:
        frappe.throw("room required")
    if not frappe.db.exists("Restaurant Table", table_name):
        frappe.throw("Table not found")

    restaurant = _current_restaurant()
    branch = None
    if restaurant:
        branch = frappe.db.get_value("Restaurant", restaurant, "branch")
    if not branch:
        branch = frappe.db.get_value(
            "Restaurant Table", table_name, "branch")

    if not frappe.db.exists("Restaurant Room", room):
        try:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room, "room_name": room,
                "branch": branch, "restaurant": restaurant,
            }).insert(ignore_permissions=True)
        except Exception:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room, "branch": branch,
            }).insert(ignore_permissions=True)

    frappe.db.set_value("Restaurant Table", table_name, "restaurant_room", room)
    frappe.db.commit()
    return {"status": "success", "room": room}
