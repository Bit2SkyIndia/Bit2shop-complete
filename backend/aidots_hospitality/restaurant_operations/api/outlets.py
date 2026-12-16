"""Multiple outlets (branches) under one login.

One business, several branch `Restaurant` records on one site. A manager/owner
can switch the ACTIVE outlet; branch staff are locked to their own outlet. The
active outlet is a per-user default, and `active_outlet()` is the single source
of truth every scoped endpoint resolves the current branch from.
"""

import frappe

_ACTIVE_KEY = "pos_active_outlet"
_ALL = "__all__"  # managers' consolidated "All branches" view


def _is_manager(user=None):
    """Owner/manager = can see & switch ALL outlets. Branch staff cannot."""
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    if "System Manager" in set(frappe.get_roles(user)):
        return True
    role = (frappe.db.get_value("User", user, "custom_pos_role") or "").lower()
    return role in ("manager",)


def _is_owner(user=None):
    """The OWNER: full access to ALL branches and the only role that can create
    Managers / add branches. = Administrator or a System Manager (the account the
    shop was registered with). A BRANCH manager (custom_pos_role=manager with an
    assigned branch) is NOT an owner -- they are scoped to their branch."""
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    return "System Manager" in set(frappe.get_roles(user))


def _main_outlet():
    """The main branch = the oldest Restaurant. It can't be removed."""
    rows = frappe.get_all("Restaurant", pluck="name", order_by="creation asc", limit=1)
    return rows[0] if rows else None


def _accessible_outlets(user=None):
    """Outlet names this user may use. Manager = all; staff = their POS Profile's
    restaurant(s); fallback = the one restaurant on the site."""
    user = user or frappe.session.user
    if _is_owner(user):
        return frappe.get_all("Restaurant", pluck="name", order_by="name asc")
    # A branch-locked staff's ASSIGNED branch (User.custom_pos_outlet) is the
    # one they operate in. Prefer it so an email staff lands on THEIR branch's
    # tables/orders/kitchen -- not the main-branch fallback.
    try:
        if frappe.db.has_column("User", "custom_pos_outlet"):
            _br = (frappe.db.get_value("User", user, "custom_pos_outlet") or "").strip()
            if _br and frappe.db.exists("Restaurant", _br):
                return [_br]
    except Exception:
        pass
    outs = []
    for parent in frappe.get_all("POS Profile User", filters={"user": user}, pluck="parent"):
        r = frappe.db.get_value("POS Profile", parent, "custom_restaurant")
        if r and r not in outs:
            outs.append(r)
    if not outs:
        # Default an unassigned staff to the MAIN branch (oldest Restaurant),
        # never an arbitrary one -- otherwise they may land on an empty branch
        # and see 0 tables/orders/KOTs while the real orders are elsewhere.
        r = _main_outlet() or frappe.db.get_value("Restaurant", {}, "name")
        if r:
            outs = [r]
    return outs


def active_outlet():
    """The session's active outlet selection, constrained to what the user may
    access. May be the special `__all__` (managers only). None => no Restaurant."""
    accessible = _accessible_outlets()
    if not accessible:
        return None
    try:
        sel = frappe.defaults.get_user_default(_ACTIVE_KEY)
    except Exception:
        sel = None
    if sel == _ALL and _is_owner():
        return _ALL
    if sel and sel in accessible:
        return sel
    return accessible[0]


def outlet_filter():
    """The concrete branch to scope a query to, or None to span ALL branches
    (manager's "All branches" view). Use this in every scoped read endpoint."""
    a = active_outlet()
    if a in (None, _ALL):
        return None
    return a


def current_outlet_for_write():
    """A concrete outlet for WRITE ops (add table, open order). In All-branches
    mode, falls back to the first accessible branch."""
    a = active_outlet()
    if a and a != _ALL:
        return a
    outs = _accessible_outlets()
    return outs[0] if outs else None


def pos_invoice_query_conditions(user=None):
    """Permission query-condition hook for POS Invoice LIST queries: scope them to
    the session's active outlet (branch). Returns '' for All-branches or when
    there is no active branch — so the Orders list, etc. show only this branch.
    Does NOT affect get_doc (billing loads a specific invoice by name)."""
    try:
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return ""
    return "`tabPOS Invoice`.custom_restaurant = {0}".format(frappe.db.escape(r))


@frappe.whitelist()
def get_my_outlets():
    """The outlets this user can work in + which one is active + whether they may
    switch (managers, or anyone with more than one accessible outlet)."""
    accessible = _accessible_outlets()
    act = active_outlet()
    is_mgr = _is_owner()  # owner-only: All-branches view, add/remove branch
    main = _main_outlet()
    has_city = frappe.db.has_column("Restaurant", "city")
    outlets = []
    # Managers with >1 branch get a consolidated "All branches" option on top.
    if is_mgr and len(accessible) > 1:
        outlets.append({
            "name": _ALL, "label": "All branches", "city": "",
            "active": act == _ALL, "is_main": False, "can_remove": False,
        })
    for name in accessible:
        city = frappe.db.get_value("Restaurant", name, "city") if has_city else None
        is_main = (name == main)
        outlets.append({
            "name": name,
            "label": name,
            "city": city or "",
            "active": name == act,
            "is_main": is_main,
            # Removable only by a manager, not the main branch, and only when
            # more than one branch exists.
            "can_remove": is_mgr and not is_main and len(accessible) > 1,
        })
    return {
        "outlets": outlets,
        "active": act,
        "can_switch": is_mgr or len(accessible) > 1,
        "can_add": is_mgr,
    }


@frappe.whitelist()
def set_active_outlet(restaurant=None):
    """Switch the active outlet (validated against what the user may access)."""
    restaurant = (restaurant or "").strip()
    if restaurant == _ALL:
        if not _is_owner():
            frappe.throw("Only the owner can view all branches")
    elif restaurant not in _accessible_outlets():
        frappe.throw("You don't have access to outlet '{0}'".format(restaurant))
    frappe.defaults.set_user_default(_ACTIVE_KEY, restaurant)
    frappe.db.commit()
    return {"status": "success", "active": restaurant}


@frappe.whitelist()
def add_outlet(name=None):
    """Create a new branch (Restaurant) under this business, cloning the base
    branch's company/branch/menu so it shares the brand. Manager-only."""
    if not _is_owner():
        frappe.throw("Only the owner can add a branch")
    name = (name or "").strip()
    if not name:
        frappe.throw("Enter a branch name")
    if frappe.db.exists("Restaurant", name):
        frappe.throw("Branch '{0}' already exists".format(name))

    base_name = _main_outlet() or frappe.db.get_value("Restaurant", {}, "name")
    company = branch = menu = None
    if base_name:
        b = frappe.get_doc("Restaurant", base_name)
        company = b.get("company")
        branch = b.get("branch")
        menu = b.get("active_menu")

    # A short, unique-ish invoice prefix from the name.
    import re
    prefix = re.sub(r"[^A-Za-z0-9]", "", name).upper()[:8] or "BR"
    p, n = prefix, 1
    while frappe.db.exists("Restaurant", {"invoice_series_prefix": p}):
        n += 1
        p = (prefix[:6] + str(n))
    prefix = p

    doc = frappe.new_doc("Restaurant")
    doc.name = name
    try:
        doc.restaurant_name = name
    except Exception:
        pass
    doc.company = company
    # Each new outlet gets its OWN Branch master (named after it), so the Branch
    # field reads the outlet's name instead of the cloned base branch.
    if not frappe.db.exists("Branch", name):
        try:
            br = frappe.new_doc("Branch")
            br.branch = name
            br.flags.ignore_permissions = True
            br.insert(ignore_permissions=True)
        except Exception:
            pass
    doc.branch = name if frappe.db.exists("Branch", name) else branch
    doc.invoice_series_prefix = prefix
    if menu:
        doc.active_menu = menu
    doc.flags.ignore_permissions = True
    doc.insert(ignore_permissions=True)

    # A default room so tables can be added to the new branch.
    room = name + " Hall"
    if not frappe.db.exists("Restaurant Room", room):
        rm = frappe.new_doc("Restaurant Room")
        rm.name = room
        try:
            rm.room_name = room
        except Exception:
            pass
        rm.restaurant = name
        rm.branch = branch
        rm.flags.ignore_permissions = True
        try:
            rm.insert(ignore_permissions=True)
        except Exception:
            pass

    frappe.db.commit()
    return {"status": "success", "name": name}


@frappe.whitelist()
def remove_outlet(name=None):
    """Remove a branch (Restaurant + its rooms/tables). Manager-only. Refuses to
    remove the main branch, the only branch, or a branch with occupied tables or
    open orders (settle & release those first)."""
    if not _is_owner():
        frappe.throw("Only the owner can remove a branch")
    name = (name or "").strip()
    if not frappe.db.exists("Restaurant", name):
        frappe.throw("Branch '{0}' not found".format(name))
    all_r = frappe.get_all("Restaurant", pluck="name")
    if len(all_r) <= 1:
        frappe.throw("Can't remove the only branch")
    if name == _main_outlet():
        frappe.throw("Can't remove the main branch")

    occupied = frappe.db.count(
        "Restaurant Table", {"restaurant": name, "status": ["!=", "Available"]})
    if occupied:
        frappe.throw("'{0}' has occupied tables — settle & release them first".format(name))
    open_orders = frappe.db.count(
        "POS Invoice", {"custom_restaurant": name, "docstatus": 0})
    if open_orders:
        frappe.throw("'{0}' has open orders — settle them first".format(name))

    # Restaurant Room has no `restaurant` column, so collect the branch's rooms
    # from its tables, delete the tables, then delete any now-empty room.
    tbls = frappe.get_all("Restaurant Table", filters={"restaurant": name},
                          fields=["name", "restaurant_room"])
    rooms = set()
    rooms.add(name + " Hall")  # the branch's default hall (may have no tables)
    for t in tbls:
        if t.get("restaurant_room"):
            rooms.add(t["restaurant_room"])
        frappe.delete_doc("Restaurant Table", t["name"], force=1, ignore_permissions=True)
    for room in rooms:
        if not frappe.db.count("Restaurant Table", {"restaurant_room": room}):
            if frappe.db.exists("Restaurant Room", room):
                frappe.delete_doc("Restaurant Room", room, force=1, ignore_permissions=True)
    frappe.delete_doc("Restaurant", name, force=1, ignore_permissions=True)

    new_active = _main_outlet()
    if active_outlet() == name:
        frappe.defaults.set_user_default(_ACTIVE_KEY, new_active)
    frappe.db.commit()
    return {"status": "success", "removed": name, "active": new_active}


# ---------------------------------------------------------------------------
# RETAIL per-branch catalog scoping. Item.custom_restaurant tags each item to a
# branch; list queries (incl. /api/resource/Item, the retail catalog source)
# are scoped to the sessions active branch. before_insert auto-tags new items


# ---------------------------------------------------------------------------
# RETAIL per-branch catalog scoping. Item.custom_restaurant tags each item to a
# branch; list queries (incl. /api/resource/Item, the retail catalog source)
# are scoped to the session's active branch. before_insert auto-tags new items
# to the branch the owner/staff is currently working in. Registered in hooks.py.
# ---------------------------------------------------------------------------

def _restaurant_col(doctype):
    """True only when the doctype's table actually has the custom_restaurant
    column. On sites where the column was never created (e.g. restaurant shops
    that don't use retail per-branch Item scoping) emitting a filter on it would
    make EVERY query — including ERPNext's own internal Item lookups during a
    Stock Reconciliation save — crash with 'Unknown column'. Guarding here means
    a missing column simply disables scoping (all rows), never a hard error."""
    try:
        return frappe.db.has_column(doctype, "custom_restaurant")
    except Exception:
        return False


def item_query_conditions(user=None):
    """permission_query_conditions hook for Item LIST queries: show only the
    active branch's items. Empty (all items) for All-branches / no active
    branch, so nothing changes for single-branch shops."""
    if not _restaurant_col("Item"):
        return ""
    try:
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return ""
    return "(`tabItem`.custom_restaurant = {0})".format(frappe.db.escape(r))


def tag_item_branch(doc, method=None):
    """before_insert on Item: (1) tag a new item to the branch being worked in,
    and (2) for a FULLY-SEPARATE per-branch catalog, allow the same item NAME on
    different branches by making item_code branch-unique when it collides with
    ANOTHER branch's item. A same-branch duplicate still errors. item_name is
    kept as typed, so the catalog still shows the plain name."""
    try:
        o = current_outlet_for_write()
        if o and not (getattr(doc, "custom_restaurant", None) or ""):
            doc.custom_restaurant = o
        code = (doc.get("item_code") or "").strip()
        if code and o and frappe.db.exists("Item", code):
            owner_br = frappe.db.get_value("Item", code, "custom_restaurant")
            if owner_br != o:
                if not (doc.get("item_name") or "").strip():
                    doc.item_name = code
                base = code
                new = base + " - " + o
                i = 2
                while frappe.db.exists("Item", new):
                    new = base + " - " + o + " " + str(i)
                    i += 1
                doc.item_code = new
                doc.name = new
    except Exception:
        pass


def tag_sale_branch(doc, method=None):
    """before_insert on Sales Invoice / POS Invoice: tag the sale (incl. credit/
    udhari) to the branch currently being worked in, so each branch's
    sales/orders/reports stay separate. Already-tagged docs are untouched."""
    try:
        if not (getattr(doc, "custom_restaurant", None) or ""):
            o = current_outlet_for_write()
            if o:
                doc.custom_restaurant = o
    except Exception:
        pass


def stock_recon_query_conditions(user=None):
    """permission_query_conditions for Stock Reconciliation LIST queries: show
    only the active branch's stock adjustments."""
    if not _restaurant_col("Stock Reconciliation"):
        return ""
    try:
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return ""
    return "(`tabStock Reconciliation`.custom_restaurant = {0})".format(frappe.db.escape(r))


def tag_doc_branch(doc, method=None):
    """Generic before_insert: tag a doc to the branch currently being worked in."""
    try:
        if not (getattr(doc, "custom_restaurant", None) or ""):
            o = current_outlet_for_write()
            if o:
                doc.custom_restaurant = o
    except Exception:
        pass


def item_group_query_conditions(user=None):
    """permission_query_conditions for Item Group LIST queries: show only the
    active branch's categories (empty for All-branches)."""
    if not _restaurant_col("Item Group"):
        return ""
    try:
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return ""
    return "(`tabItem Group`.custom_restaurant = {0})".format(frappe.db.escape(r))


def _branch_list_cond(table):
    """OR-null branch filter for LIST queries: the active branch's rows PLUS any
    untagged rows (so shared defaults like Walk-In never disappear). Empty for
    All-branches / no active branch."""
    if not _restaurant_col(table):
        return ""
    try:
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return ""
    return "(`tab{0}`.custom_restaurant = {1} OR IFNULL(`tab{0}`.custom_restaurant,'') = '')".format(table, frappe.db.escape(r))


def sales_invoice_query_conditions(user=None):
    return _branch_list_cond("Sales Invoice")


def pos_invoice_list_conditions(user=None):
    return _branch_list_cond("POS Invoice")


def customer_query_conditions(user=None):
    return _branch_list_cond("Customer")


def purchase_invoice_query_conditions(user=None):
    return _branch_list_cond("Purchase Invoice")


def tag_customer_branch(doc, method=None):
    """before_insert on Customer: tag a new customer to the active branch, but
    never tag the shared Walk-In default (it must show on every branch)."""
    try:
        nm = (doc.get("customer_name") or doc.get("name") or "").strip()
        if nm == "Walk-In Customer":
            return
        if not (getattr(doc, "custom_restaurant", None) or ""):
            o = current_outlet_for_write()
            if o:
                doc.custom_restaurant = o
    except Exception:
        pass
