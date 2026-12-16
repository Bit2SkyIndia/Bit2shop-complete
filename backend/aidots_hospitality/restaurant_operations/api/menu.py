import frappe
from frappe import _


@frappe.whitelist()
def get_menu_items(menu=None, course=None, search=None):
    """Get menu items with optional filters"""
    _ensure_food_fields()
    filters = {}

    if menu:
        filters["parent"] = menu
    if course:
        filters["course"] = course

    _mi_code = frappe.db.has_column("Menu Item", "custom_pos_code")
    items = frappe.get_all(
        "Menu Item",
        filters=filters,
        fields=["item", "item_name", "rate", "course", "idx"]
        + (["custom_pos_code"] if _mi_code else []),
        order_by="idx asc"
    )

    if search:
        search = search.lower()
        items = [i for i in items if search in i.item_name.lower()]

    # Get additional item details
    for item in items:
        item_doc = frappe.get_cached_doc("Item", item.item)
        item["item_group"] = item_doc.item_group
        item["image"] = item_doc.image
        item["description"] = item_doc.description
        item["pos_code"] = (item.get("custom_pos_code")
                            or item_doc.get("custom_pos_code") or "")
        item["food_type"] = (item_doc.get("custom_food_type") or "veg")
        item["spicy"] = 1 if item_doc.get("custom_spicy") else 0

        # Get add-ons if any
        item["add_ons"] = frappe.get_all(
            "Item Add On",
            filters={"parent": item.item},
            fields=["item"]
        )

        # Get variants if any
        item["variants"] = frappe.get_all(
            "POS Item Variants",
            filters={"parent": item.item},
            fields=["item"]
        )

    return items


@frappe.whitelist()
def get_menu_courses(menu=None):
    """Get all courses for a menu"""
    courses = []

    if menu:
        menu_doc = frappe.get_doc("Restaurant Menu", menu)
        course_names = list(set([item.course for item in menu_doc.items if item.course]))

        for course_name in course_names:
            courses.append({
                "name": course_name,
                "course_name": course_name,
            })
    else:
        courses = frappe.get_all(
            "Menu Course",
            fields=["name", "course"],
            order_by="course asc"
        )
        # Map to expected format
        courses = [{"name": c.name, "course_name": c.course} for c in courses]

    return courses


@frappe.whitelist()
def get_active_menu(restaurant=None, room=None, order_type=None):
    """Get the active menu for a restaurant/room/order_type"""
    if not restaurant:
        frappe.throw(_("Restaurant is required"))

    restaurant_doc = frappe.get_doc("Restaurant", restaurant)
    menu = None

    # Check room-wise menu
    if room and restaurant_doc.room_wise_menu:
        for rm in restaurant_doc.menu_for_room:
            if rm.room == room:
                menu = rm.menu
                break

    # Check order-type wise menu
    if not menu and order_type and restaurant_doc.order_type_wise_menu:
        for ot in restaurant_doc.order_type_menu:
            if ot.order_type == order_type:
                menu = ot.menu
                break

    # Fall back to default menu
    if not menu:
        menu = restaurant_doc.active_menu

    if not menu:
        frappe.throw(_("No active menu found for this restaurant"))

    # Get menu details
    menu_doc = frappe.get_doc("Restaurant Menu", menu)

    return {
        "name": menu_doc.name,
        "menu_name": menu_doc.name,
        "price_list": menu_doc.get("price_list"),
        "items": get_menu_items(menu=menu)
    }


@frappe.whitelist()
def get_item_price(item_code, price_list=None, menu=None):
    """Get item price from price list or menu"""
    rate = 0

    if menu:
        rate = frappe.db.get_value(
            "Menu Item",
            {"parent": menu, "item": item_code},
            "rate"
        )

    if not rate and price_list:
        rate = frappe.db.get_value(
            "Item Price",
            {"item_code": item_code, "price_list": price_list, "selling": 1},
            "price_list_rate"
        )

    if not rate:
        rate = frappe.db.get_value("Item", item_code, "standard_rate") or 0

    return {"item_code": item_code, "rate": rate}

@frappe.whitelist()
def get_shop_menu_items():
    """Restaurant menu items for the LOGGED-IN user's shop, scoped via the
    user's POS Profile -> custom_restaurant -> active menu. Runs with elevated
    read so shop users don't need direct permission on Restaurant Menu / Item /
    Item Price. Mirrors the retail get_shop_items scoping so restaurants can be
    multi-tenant on a shared site: each shop's POS Profile points at its own
    Restaurant + active menu, and this returns only that shop's menu.
    """
    _ensure_food_fields()
    # Scope to the CURRENTLY ACTIVE branch's own menu (outlet switcher aware).
    restaurant, menu = _shop_restaurant_menu()
    if not restaurant:
        return {"items": [], "restaurant": None, "menu": None}
    if not menu:
        return {"items": [], "restaurant": restaurant, "menu": None}

    _ensure_soldout_field()
    _mi_code = frappe.db.has_column("Menu Item", "custom_pos_code")
    _mi_so = frappe.db.has_column("Menu Item", "custom_sold_out")
    rows = frappe.get_all(
        "Menu Item",
        filters={"parent": menu},
        fields=["item", "item_name", "rate", "course", "idx"]
        + (["custom_pos_code"] if _mi_code else [])
        + (["custom_sold_out"] if _mi_so else []),
        order_by="idx asc",
        ignore_permissions=True,
    )
    out = []
    for r in rows:
        code = r.get("item")
        idoc = frappe.get_cached_doc("Item", code) \
            if code and frappe.db.exists("Item", code) else None
        rate = r.get("rate") or 0
        if not rate and idoc:
            rate = idoc.get("standard_rate") or 0
        out.append({
            "item_code": code,
            "item_name": r.get("item_name") or code,
            "rate": rate,
            "course": r.get("course"),
            "item_group": idoc.item_group if idoc else None,
            "image": idoc.image if idoc else None,
            "description": idoc.description if idoc else None,
            "custom_gst_rate": (idoc.get("custom_gst_rate") if idoc else 0) or 0,
            # Per-branch code (menu row) wins; fall back to the shared Item.
            "pos_code": (r.get("custom_pos_code")
                         or (idoc.get("custom_pos_code") if idoc else "")
                         or ""),
            "food_type": (idoc.get("custom_food_type") if idoc else "") or "veg",
            "spicy": 1 if (idoc and idoc.get("custom_spicy")) else 0,
            "sold_out": 1 if r.get("custom_sold_out") else 0,
        })
    return {"items": out, "restaurant": restaurant, "menu": menu}


def _ensure_food_fields():
    """Create custom_food_type + custom_spicy on Item if this site lacks them
    (every current + future new site self-heals on first menu use)."""
    if frappe.db.has_column("Item", "custom_food_type") and \
            frappe.db.has_column("Item", "custom_spicy"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"Item": [
            {"fieldname": "custom_food_type", "label": "Food Type",
             "fieldtype": "Data", "insert_after": "item_group"},
            {"fieldname": "custom_spicy", "label": "Spicy",
             "fieldtype": "Check", "insert_after": "custom_food_type"},
        ]}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


def _set_food_tags(item_code, food_type, spicy):
    """Persist Veg/Non-veg/Egg + Spicy on the ITEM (intrinsic to the dish, not
    per-branch)."""
    _ensure_food_fields()
    ft = (food_type or "").strip().lower()
    if ft in ("veg", "nonveg", "non-veg", "egg") and \
            frappe.db.has_column("Item", "custom_food_type"):
        norm = {"non-veg": "nonveg"}.get(ft, ft)
        frappe.db.set_value("Item", item_code, "custom_food_type", norm)
    if spicy is not None and frappe.db.has_column("Item", "custom_spicy"):
        on = 1 if str(spicy).strip().lower() in ("1", "true", "yes") else 0
        frappe.db.set_value("Item", item_code, "custom_spicy", on)


def _ensure_soldout_field():
    """Create custom_sold_out (Check) on Menu Item so a branch can 86 a dish
    (per-branch, since each branch has its own menu). Self-heals per site."""
    if frappe.db.has_column("Menu Item", "custom_sold_out"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"Menu Item": [
            {"fieldname": "custom_sold_out", "label": "Sold Out",
             "fieldtype": "Check", "insert_after": "rate"},
        ]}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


@frappe.whitelist()
def set_menu_item_availability(item_code, sold_out):
    """Mark a dish Sold Out / Available on the ACTIVE branch's menu (86-ing).
    Per-branch: only the current outlet's menu row is changed."""
    _ensure_soldout_field()
    restaurant, menu = _shop_restaurant_menu()
    if not menu:
        frappe.throw(_("No active menu for this shop"))
    on = 1 if str(sold_out).strip().lower() in ("1", "true", "yes") else 0
    rows = frappe.get_all("Menu Item",
                          filters={"parent": menu, "item": item_code},
                          pluck="name", ignore_permissions=True)
    if not rows:
        frappe.throw(_("Item {0} is not on this menu").format(item_code))
    for name in rows:
        frappe.db.set_value("Menu Item", name, "custom_sold_out", on,
                            update_modified=False)
    frappe.db.commit()
    return {"item_code": item_code, "sold_out": on, "menu": menu}


@frappe.whitelist()
def add_shop_menu_item(item_name, rate=0, course=None, description=None, pos_code=None, food_type=None, spicy=None):
    """Add a new dish to the LOGGED-IN shop's active restaurant menu. Creates
    the underlying Item (non-stock) + its course (Item Group + Menu Course) if
    needed, then appends a Menu Item row (deduped). Elevated write so shop users
    without direct doctype permissions can add via the app."""
    item_name = (item_name or "").strip()
    if not item_name:
        frappe.throw("Item name is required")
    try:
        rate = float(rate or 0)
    except (TypeError, ValueError):
        rate = 0
    course = (course or "").strip() or "Menu"

    # Add to the CURRENTLY ACTIVE branch's OWN menu, so a dish added on one
    # branch is NOT visible on another branch.
    restaurant, menu = _shop_restaurant_menu()
    if not restaurant:
        frappe.throw("No restaurant found for this shop")
    if not menu:
        frappe.throw("This restaurant has no active menu")

    # course -> Item Group + Menu Course
    if not frappe.db.exists("Item Group", course):
        try:
            frappe.get_doc({
                "doctype": "Item Group", "item_group_name": course,
                "parent_item_group": "All Item Groups", "is_group": 0,
            }).insert(ignore_permissions=True)
        except Exception:
            course = "All Item Groups"
    if not frappe.db.exists("Menu Course", course):
        try:
            frappe.get_doc({"doctype": "Menu Course",
                            "course": course}).insert(ignore_permissions=True)
        except Exception:
            pass

    # Item (non-stock dish). Item names are CASE-INSENSITIVE in Frappe, so REUSE
    # an existing item (any case) instead of creating a near-duplicate that would
    # later collide on its Item Price when the menu's price list is rebuilt.
    code = item_name
    existing_code = frappe.db.exists("Item", code)
    if existing_code:
        code = existing_code  # canonical existing item code (correct case)
    else:
        doc = {
            "doctype": "Item", "item_code": code, "item_name": item_name,
            "item_group": course if frappe.db.exists("Item Group", course)
            else "All Item Groups",
            "stock_uom": "Nos", "is_stock_item": 0, "standard_rate": rate,
        }
        if description:
            doc["description"] = description
        frappe.get_doc(doc).insert(ignore_permissions=True)

    # Veg/Non-veg/Egg + Spicy are dish-level — set on the Item.
    _set_food_tags(code, food_type, spicy)

    # Append to THIS branch's menu. Dedupe case-insensitively so the same dish is
    # never listed (or priced) twice on one branch -- that double-price is what
    # raised ItemPriceDuplicateItem. If it's already here, say so clearly.
    menu_doc = frappe.get_doc("Restaurant Menu", menu)
    if any((r.item or "").strip().lower() == code.strip().lower()
           for r in menu_doc.items):
        frappe.throw("'{0}' is already on this branch's menu.".format(code))
    _code = (pos_code or "").strip().upper() or None
    _mi_code = frappe.db.has_column("Menu Item", "custom_pos_code")
    if _code and _mi_code:
        # Per-branch uniqueness: no other dish on THIS branch's menu may use it.
        for _r in menu_doc.items:
            if (_r.get("custom_pos_code") or "").strip().upper() == _code:
                frappe.throw(
                    "POS code '{0}' is already used on this branch's menu."
                    .format(_code))
    _row = {
        "item": code, "item_name": item_name, "rate": rate,
        "course": course if frappe.db.exists("Menu Course", course) else None,
    }
    if _mi_code:
        _row["custom_pos_code"] = _code
    menu_doc.append("items", _row)
    menu_doc.save(ignore_permissions=True)
    if _code and not _mi_code:
        # Legacy sites without the per-branch field: keep the old Item-level code.
        frappe.db.set_value("Item", code, "custom_pos_code", _code)
    frappe.db.commit()
    return {"item_code": code, "item_name": item_name, "rate": rate,
            "course": course, "menu": menu, "restaurant": restaurant}


@frappe.whitelist()
def update_shop_menu_item(item_code, rate=None, course=None, pos_code=None, food_type=None, spicy=None, item_name=None):
    """Update an existing dish on the LOGGED-IN shop's active menu: its rate
    and/or course. (The image is set separately on the Item via the app.)
    Elevated write so shop users can edit via the app."""
    item_code = (item_code or "").strip()
    if not item_code or not frappe.db.exists("Item", item_code):
        frappe.throw("Item not found: {}".format(item_code))

    restaurant, menu = _shop_restaurant_menu()
    if not menu:
        frappe.throw("This restaurant has no active menu")

    new_rate = None
    if rate is not None and str(rate) != "":
        try:
            new_rate = float(rate)
        except (TypeError, ValueError):
            new_rate = None
    course = (course or "").strip() or None
    new_name = (item_name or "").strip()
    if new_name and frappe.db.exists("Item", item_code):
        frappe.db.set_value("Item", item_code, "item_name", new_name)  # set item name early

    if course and not frappe.db.exists("Menu Course", course):
        try:
            if not frappe.db.exists("Item Group", course):
                frappe.get_doc({
                    "doctype": "Item Group", "item_group_name": course,
                    "parent_item_group": "All Item Groups", "is_group": 0,
                }).insert(ignore_permissions=True)
            frappe.get_doc({"doctype": "Menu Course",
                            "course": course}).insert(ignore_permissions=True)
        except Exception:
            course = None

    menu_doc = frappe.get_doc("Restaurant Menu", menu)
    for row in menu_doc.items:
        if row.item == item_code:
            if new_rate is not None:
                row.rate = new_rate
            if course:
                row.course = course
            if new_name:
                row.item_name = new_name
            break
    menu_doc.save(ignore_permissions=True)

    if new_rate is not None:
        frappe.db.set_value("Item", item_code, "standard_rate", new_rate)
        # Keep any existing Item Price rows in sync so retail / price-list
        # fallback paths never read a stale price after an edit. (Update only;
        # we do not create new price-list rows here.)
        for _ip in frappe.get_all("Item Price", filters={"item_code": item_code}, pluck="name"):
            frappe.db.set_value("Item Price", _ip, "price_list_rate", new_rate)
    if course:
        frappe.db.set_value("Item", item_code, "item_group", course)
    _set_food_tags(item_code, food_type, spicy)
    if pos_code is not None:
        code = (pos_code or "").strip().upper() or None
        if frappe.db.has_column("Menu Item", "custom_pos_code"):
            # Per-branch code: store on THIS menu's row, unique within the menu.
            if code:
                for _r in menu_doc.items:
                    if _r.item != item_code and \
                       (_r.get("custom_pos_code") or "").strip().upper() == code:
                        frappe.throw(
                            "POS code '{0}' is already used on this branch's menu."
                            .format(code))
            _set = False
            for _r in menu_doc.items:
                if _r.item == item_code:
                    _r.custom_pos_code = code
                    _set = True
                    break
            if _set:
                menu_doc.save(ignore_permissions=True)
        else:
            # Legacy sites: fall back to the shared Item-level code.
            if code:
                other = frappe.db.get_value(
                    "Item", {"custom_pos_code": code, "name": ["!=", item_code]},
                    "name")
                if other:
                    other_name = frappe.db.get_value(
                        "Item", other, "item_name") or other
                    frappe.throw(
                        "POS code '{0}' is already used by '{1}'. Pick a "
                        "different code.".format(code, other_name))
            frappe.db.set_value("Item", item_code, "custom_pos_code", code)
    frappe.db.commit()
    return {"item_code": item_code, "rate": new_rate, "course": course}


def _ensure_branch_menu(restaurant):
    """Guarantee `restaurant` has its OWN Restaurant Menu (not one shared with
    another branch), so a dish added on one branch never shows on another. If
    the branch's active_menu is missing OR shared with a different branch,
    create '<restaurant> Menu' (copying the shared menu's items so nothing
    disappears) and point the branch at it. Idempotent."""
    if not restaurant:
        return None
    menu = frappe.db.get_value("Restaurant", restaurant, "active_menu")
    if menu:
        shared_with = frappe.get_all(
            "Restaurant",
            filters={"active_menu": menu, "name": ["!=", restaurant]},
            pluck="name")
        if not shared_with:
            return menu  # already dedicated to this branch
    new_name = "%s Menu" % restaurant
    suffix = 1
    while frappe.db.exists("Restaurant Menu", new_name):
        owner = frappe.db.get_value(
            "Restaurant", {"active_menu": new_name}, "name")
        if owner in (None, restaurant):
            break
        suffix += 1
        new_name = "%s Menu %d" % (restaurant, suffix)
    if not frappe.db.exists("Restaurant Menu", new_name):
        doc = frappe.new_doc("Restaurant Menu")
        doc.name = new_name
        try:
            doc.enabled = 1
        except Exception:
            pass
        try:
            doc.branch = frappe.db.get_value("Restaurant", restaurant, "branch")
        except Exception:
            pass
        if menu:
            src_pl = frappe.db.get_value("Restaurant Menu", menu, "price_list")
            if src_pl:
                try:
                    doc.price_list = src_pl
                except Exception:
                    pass
            for mr in frappe.get_all(
                    "Menu Item", filters={"parent": menu},
                    fields=["item", "item_name", "rate", "course",
                            "special_dish", "disabled", "course_icon"],
                    order_by="idx asc"):
                doc.append("items", {
                    "item": mr.get("item"), "item_name": mr.get("item_name"),
                    "rate": mr.get("rate"), "course": mr.get("course"),
                    "special_dish": mr.get("special_dish"),
                    "disabled": mr.get("disabled"),
                    "course_icon": mr.get("course_icon"),
                })
        doc.flags.ignore_permissions = True
        doc.insert(ignore_permissions=True)
    frappe.db.set_value("Restaurant", restaurant, "active_menu", new_name)
    frappe.db.commit()
    return new_name


def _shop_restaurant_menu():
    """(restaurant, menu) for the CURRENTLY ACTIVE branch. Prefers the outlet
    switcher so each branch reads/writes its OWN menu; falls back to the user's
    POS Profile restaurant, then the main branch. Guarantees the branch has a
    dedicated menu (see _ensure_branch_menu)."""
    restaurant = None
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        restaurant = outlet_filter()
    except Exception:
        restaurant = None
    if not restaurant:
        user = frappe.session.user
        for pr in frappe.get_all("POS Profile User", filters={"user": user},
                                 fields=["parent"]):
            r = frappe.db.get_value(
                "POS Profile", pr["parent"], "custom_restaurant")
            if r:
                restaurant = r
                break
    if not restaurant:
        from aidots_hospitality.restaurant_operations.api.outlets import _main_outlet
        restaurant = _main_outlet() \
            or frappe.db.get_value(
                "Restaurant", {"active_menu": ["not in", ["", None]]}, "name") \
            or frappe.db.get_value("Restaurant", {}, "name")
    menu = _ensure_branch_menu(restaurant) if restaurant else None
    return restaurant, menu


def _ensure_course(course):
    if not frappe.db.exists("Item Group", course):
        frappe.get_doc({
            "doctype": "Item Group", "item_group_name": course,
            "parent_item_group": "All Item Groups", "is_group": 0,
        }).insert(ignore_permissions=True)
    if not frappe.db.exists("Menu Course", course):
        frappe.get_doc({"doctype": "Menu Course",
                        "course": course}).insert(ignore_permissions=True)


@frappe.whitelist()
def get_shop_menu_courses():
    """All categories (courses) for the shop's active menu — INCLUDING empty
    ones (Menu Course docs), so a just-added category still shows before it has
    any dishes. Returns a list of course names."""
    restaurant, menu = _shop_restaurant_menu()
    names = set()
    if menu:
        for r in frappe.get_all("Menu Item", filters={"parent": menu},
                                fields=["course"], ignore_permissions=True):
            if r.get("course"):
                names.add(r["course"])
    for mc in frappe.get_all("Menu Course",
                             fields=["name", "course"], ignore_permissions=True):
        names.add(mc.get("course") or mc.get("name"))
    names.discard("All Item Groups")
    return sorted(n for n in names if n)


@frappe.whitelist()
def add_shop_course(course):
    """Create a new empty category for the shop (Item Group + Menu Course)."""
    course = (course or "").strip()
    if not course:
        frappe.throw("Category name is required")
    _ensure_course(course)
    frappe.db.commit()
    return {"course": course}


@frappe.whitelist()
def rename_shop_course(old_course, new_course):
    """Rename a category: create the new one and move every dish from the old
    category to it (both the Item's group and the Menu Item rows)."""
    old_course = (old_course or "").strip()
    new_course = (new_course or "").strip()
    if not old_course or not new_course:
        frappe.throw("Both the old and new category names are required")
    if old_course == new_course:
        return {"old": old_course, "new": new_course}
    _ensure_course(new_course)

    restaurant, menu = _shop_restaurant_menu()
    if menu:
        md = frappe.get_doc("Restaurant Menu", menu)
        for row in md.items:
            if (row.course or "") == old_course:
                row.course = new_course
                if row.item and frappe.db.exists("Item", row.item):
                    frappe.db.set_value("Item", row.item, "item_group", new_course)
        md.save(ignore_permissions=True)
    for it in frappe.get_all("Item", filters={"item_group": old_course},
                             pluck="name"):
        frappe.db.set_value("Item", it, "item_group", new_course)

    # drop the now-unused old Menu Course (keep the Item Group to be safe)
    if frappe.db.exists("Menu Course", old_course):
        try:
            frappe.delete_doc("Menu Course", old_course,
                              ignore_permissions=True, force=True)
        except Exception:
            pass
    frappe.db.commit()
    return {"old": old_course, "new": new_course}


@frappe.whitelist()
def move_course_items(from_course, to_course):
    """Reassign every dish in `from_course` to `to_course` (both the Item's
    item_group and the shop's Menu Item.course), so the source category can then
    be deleted cleanly."""
    from_course = (from_course or "").strip()
    to_course = (to_course or "").strip()
    if not from_course or not to_course:
        frappe.throw("Both categories are required")
    if from_course == to_course:
        return {"moved": 0}
    if not frappe.db.exists("Item Group", to_course):
        frappe.throw("Target category '{0}' does not exist".format(to_course))
    restaurant, menu = _shop_restaurant_menu()
    moved = 0
    for it in frappe.get_all("Item", filters={"item_group": from_course}, pluck="name"):
        frappe.db.set_value("Item", it, "item_group", to_course)
        moved += 1
    if menu:
        for mi in frappe.get_all("Menu Item",
                                 filters={"parent": menu, "course": from_course},
                                 pluck="name"):
            frappe.db.set_value("Menu Item", mi, "course", to_course)
    frappe.db.commit()
    return {"moved": moved, "to": to_course}


@frappe.whitelist()
def delete_shop_course(course):
    """Delete a category. Refuses if dishes still use it (move/delete them
    first). Removes the Menu Course (and the Item Group if empty)."""
    course = (course or "").strip()
    if not course:
        frappe.throw("Category name is required")
    restaurant, menu = _shop_restaurant_menu()
    in_use = 0
    if menu:
        in_use = frappe.db.count("Menu Item", {"parent": menu, "course": course})
    in_use += frappe.db.count("Item", {"item_group": course, "disabled": 0})
    if in_use:
        frappe.throw(
            "'{0}' still has {1} dish(es). Move or remove them first.".format(
                course, in_use))
    if frappe.db.exists("Menu Course", course):
        frappe.delete_doc("Menu Course", course, ignore_permissions=True, force=True)
    if frappe.db.exists("Item Group", course):
        try:
            frappe.delete_doc("Item Group", course, ignore_permissions=True, force=True)
        except Exception:
            pass
    # Also remove the matching KITCHEN (Production Unit) so the cook-category
    # field no longer offers a category that was just deleted, and un-pin any
    # cook who was assigned to it (so they aren't stranded on a dead kitchen).
    if frappe.db.exists("Production Unit", course):
        for u in frappe.get_all("User",
                                filters={"custom_kitchen_station": course},
                                pluck="name"):
            frappe.db.set_value("User", u, "custom_kitchen_station", "")
        try:
            frappe.delete_doc("Production Unit", course,
                              ignore_permissions=True, force=True)
        except Exception:
            pass
    frappe.db.commit()
    return {"deleted": course}


@frappe.whitelist()
def delete_shop_menu_item(item_code):
    """Remove a dish from the logged-in shop's menu. Drops the menu row and
    disables the Item (so it vanishes from the grid but any past orders that
    reference it stay intact -- a hard delete would fail if it is used)."""
    item_code = (item_code or "").strip()
    if not item_code:
        frappe.throw("Item code required")
    restaurant, menu = _shop_restaurant_menu()
    if menu:
        menu_doc = frappe.get_doc("Restaurant Menu", menu)
        kept = [r for r in menu_doc.items if r.item != item_code]
        if len(kept) != len(menu_doc.items):
            menu_doc.set("items", kept)
            menu_doc.save(ignore_permissions=True)
    if frappe.db.exists("Item", item_code):
        frappe.db.set_value("Item", item_code, "disabled", 1)
    frappe.db.commit()
    return {"ok": True, "item_code": item_code}
