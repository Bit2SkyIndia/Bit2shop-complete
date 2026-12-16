"""Create a new shop INSIDE the current site (many shops, one site, one URL).

Each shop is fully self-contained and additive - nothing existing is deleted,
so the restaurant company stays untouched:

  * Company (INR, India) - auto-creates its own accounts + warehouses
  * Warehouse  = the company's "Stores - <abbr>"
  * Item Group tree: one parent group per shop, categories nested under it,
    so the shop's POS Profile (filtered to that parent) only ever shows this
    shop's products
  * Items (stock 0) + Item Price under Standard Selling, item codes prefixed
    with the shop abbr so they never collide across shops
  * POS Profile scoped to the shop (company + warehouse + item groups + user)
  * A login User (their email or phone) with the password they chose

The app polls get_provisioning_status(); on "ready" it logs in with the
returned admin_user / admin_password against the same site URL.
"""
import frappe
import json
import re
import traceback


# -- helpers ------------------------------------------------------------------
def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "shop"


def _abbr(name, maxlen=5):
    words = re.findall(r"[A-Za-z0-9]+", (name or "").upper())
    ab = "".join(w[0] for w in words) if words else "SHP"
    ab = (ab or "SHP")[:maxlen]
    base, i = ab, 1
    while frappe.db.exists("Company", {"abbr": ab}):
        i += 1
        ab = (base[:maxlen - 1] + str(i))[:maxlen]
    return ab


def _unique_company_name(name):
    base = (name or "Shop").strip()
    nm, i = base, 1
    while frappe.db.exists("Company", nm):
        i += 1
        nm = "{0} {1}".format(base, i)
    return nm


def _unique_pos_name(shop_name):
    base = (shop_name or "Shop").strip() + " POS"
    nm, i = base, 1
    while frappe.db.exists("POS Profile", nm):
        i += 1
        nm = "{0} {1}".format(base, i)
    return nm


def _unique_email(email, shop_name):
    em = (email or "").strip().lower()
    if not em:
        em = _slug(shop_name) + "@easypos.shop"
    base, i = em, 1
    while frappe.db.exists("User", em):
        i += 1
        if "@" in base:
            local, dom = base.split("@", 1)
            em = "{0}{1}@{2}".format(local, i, dom)
        else:
            em = "{0}{1}".format(base, i)
    return em


def _resolve_catalog(items, business_type):
    """Prefer the app-supplied (customised) item list; else bundled starter."""
    custom = None
    if items:
        try:
            custom = json.loads(items) if isinstance(items, str) else items
        except Exception:
            custom = None
    if custom:
        cats, brands, out = [], [], []
        for it in custom:
            c = (it.get("category") or "").strip()
            b = (it.get("brand") or "").strip()
            if c and c not in cats:
                cats.append(c)
            if b and b not in brands:
                brands.append(b)
            out.append({"name": it.get("name"), "category": c, "brand": b,
                        "rate": it.get("rate") or 0})
        return {"categories": cats, "brands": brands, "items": out}
    from aidots_hospitality.tenant.starter_data import get_starter_data_any
    data = get_starter_data_any(business_type) or {}
    out = [{"name": n, "category": c, "brand": b or "", "rate": r}
           for (n, c, b, r, s) in data.get("items", [])]
    return {"categories": data.get("categories", []),
            "brands": data.get("brands", []), "items": out}


def _company_account(company, account_types=None, name_like=None):
    if account_types:
        for at in account_types:
            a = frappe.db.get_value(
                "Account", {"company": company, "account_type": at,
                            "is_group": 0}, "name")
            if a:
                return a
    if name_like:
        for nm in name_like:
            a = frappe.db.get_value(
                "Account", {"company": company, "account_name": nm,
                            "is_group": 0}, "name")
            if a:
                return a
    return None


def _ensure_cash_account(company):
    """POS needs the Cash mode of payment to have an account for the company."""
    if not frappe.db.exists("Mode of Payment", "Cash"):
        return
    acc = _company_account(company, ["Cash"], ["Cash"])
    if not acc:
        return
    mop = frappe.get_doc("Mode of Payment", "Cash")
    if not any((r.company == company) for r in mop.accounts):
        mop.append("accounts", {"company": company, "default_account": acc})
        mop.save(ignore_permissions=True)
        frappe.db.commit()


# -- main worker --------------------------------------------------------------
def _ensure_branch(name="Main"):
    """A Branch is mandatory on Restaurant / Restaurant Menu. Reuse any existing
    one, else create it (Branch is org-wide, not company-scoped)."""
    b = frappe.db.get_value("Branch", {}, "name")
    if b:
        return b
    return frappe.get_doc({"doctype": "Branch", "branch": name}).insert(
        ignore_permissions=True).name


def _provision_restaurant_docs(company_name, abbr, shop_name, catalog):
    """Turn the (already-created) catalog Items into Menu Courses + a Restaurant
    Menu + a Restaurant for this shop, and return the Restaurant name. The menu
    items reference the Items provisioned as `<ABBR>-<slug>` above."""
    branch = _ensure_branch()

    # Menu Courses (one per catalog category).
    for course in catalog.get("categories", []):
        course = (course or "").strip()
        if course and not frappe.db.exists("Menu Course", course):
            try:
                frappe.get_doc({"doctype": "Menu Course",
                                "course": course}).insert(
                    ignore_permissions=True)
            except Exception:
                pass

    # Menu Item rows -> the created Items.
    menu_rows = []
    for it in catalog.get("items", []):
        name = (it.get("name") or "").strip()
        if not name:
            continue
        code = "{0}-{1}".format(abbr, _slug(name))[:140]
        if not frappe.db.exists("Item", code):
            continue
        menu_rows.append({
            "item": code, "item_name": name,
            "rate": it.get("rate") or 0,
            "course": (it.get("category") or "").strip() or None,
        })
    if not menu_rows:
        return None

    menu_name = "{0} Menu".format(company_name)[:140]
    if not frappe.db.exists("Restaurant Menu", menu_name):
        frappe.get_doc({
            "doctype": "Restaurant Menu", "name": menu_name,
            "menu_name": menu_name, "branch": branch, "items": menu_rows,
        }).insert(ignore_permissions=True)

    rest_name = company_name[:140]
    if not frappe.db.exists("Restaurant", rest_name):
        frappe.get_doc({
            "doctype": "Restaurant", "name": rest_name,
            "restaurant_name": shop_name or company_name,
            "company": company_name, "branch": branch,
            "invoice_series_prefix": (abbr or "RST") + "-",
            "active_menu": menu_name,
        }).insert(ignore_permissions=True)

    # A default room + a handful of tables so the new restaurant isn't empty
    # (and, once scoped, only shows ITS OWN tables).
    room_name = "{0} - Main Hall".format(abbr)[:140]
    if not frappe.db.exists("Restaurant Room", room_name):
        try:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room_name,
                "room_name": "Main Hall", "branch": branch,
                "restaurant": rest_name,
            }).insert(ignore_permissions=True)
        except Exception:
            frappe.get_doc({
                "doctype": "Restaurant Room", "name": room_name,
                "branch": branch,
            }).insert(ignore_permissions=True)
    for i in range(1, 7):
        tname = "{0}-T{1}".format(abbr, i)[:140]
        if not frappe.db.exists("Restaurant Table", tname):
            try:
                frappe.get_doc({
                    "doctype": "Restaurant Table", "name": tname,
                    "restaurant": rest_name, "restaurant_room": room_name,
                    "no_of_seats": 4, "status": "Available",
                }).insert(ignore_permissions=True)
            except Exception:
                pass
    frappe.db.commit()
    return rest_name


def provision_shop_in_site(token, shop_name, business_name, phone, address,
                           password, email=None, gst=None, business_type=None,
                           items=None):
    from aidots_hospitality.tenant.api import write_status
    try:
        write_status(token, status="creating",
                     message="Creating your shop...")

        company_name = _unique_company_name(business_name or shop_name)
        abbr = _abbr(business_name or shop_name)

        # 1) Company (auto-creates chart of accounts + warehouses)
        frappe.get_doc({
            "doctype": "Company",
            "company_name": company_name,
            "abbr": abbr,
            "default_currency": "INR",
            "country": "India",
            "create_chart_of_accounts_based_on": "Standard Template",
            "chart_of_accounts": "Standard",
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        if gst:
            try:
                frappe.db.set_value("Company", company_name, "tax_id", gst)
            except Exception:
                pass

        warehouse = (
            frappe.db.get_value(
                "Warehouse",
                {"company": company_name, "warehouse_name": "Stores"}, "name")
            or frappe.db.get_value(
                "Warehouse",
                {"company": company_name, "is_group": 0}, "name"))

        # 2) Item Group tree (per-shop isolation)
        write_status(token, status="configuring",
                     message="Setting up your products...")
        parent_group = company_name
        if not frappe.db.exists("Item Group", parent_group):
            frappe.get_doc({
                "doctype": "Item Group", "item_group_name": parent_group,
                "parent_item_group": "All Item Groups", "is_group": 1,
            }).insert(ignore_permissions=True)

        catalog = _resolve_catalog(items, business_type)
        cat_map = {}
        for cat in catalog.get("categories", []):
            if not cat:
                continue
            g = "{0} - {1}".format(cat, abbr)[:140]
            if not frappe.db.exists("Item Group", g):
                frappe.get_doc({
                    "doctype": "Item Group", "item_group_name": g,
                    "parent_item_group": parent_group, "is_group": 0,
                }).insert(ignore_permissions=True)
            cat_map[cat] = g
        frappe.db.commit()

        for br in catalog.get("brands", []):
            if br and not frappe.db.exists("Brand", br):
                try:
                    frappe.get_doc({"doctype": "Brand", "brand": br}).insert(
                        ignore_permissions=True)
                except Exception:
                    pass

        price_list = (frappe.db.get_value(
            "Price List", {"selling": 1, "name": "Standard Selling"}, "name")
            or frappe.db.get_value("Price List", {"selling": 1}, "name")
            or "Standard Selling")

        for it in catalog.get("items", []):
            name = (it.get("name") or "").strip()
            if not name:
                continue
            code = "{0}-{1}".format(abbr, _slug(name))[:140]
            if frappe.db.exists("Item", code):
                continue
            grp = cat_map.get((it.get("category") or "").strip(), parent_group)
            doc = {
                "doctype": "Item", "item_code": code, "item_name": name,
                "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1,
                "standard_rate": it.get("rate") or 0,
            }
            if it.get("brand"):
                doc["brand"] = it["brand"]
            try:
                frappe.get_doc(doc).insert(ignore_permissions=True)
            except Exception:
                continue
            if it.get("rate"):
                try:
                    frappe.get_doc({
                        "doctype": "Item Price", "item_code": code,
                        "price_list": price_list,
                        "price_list_rate": it["rate"],
                    }).insert(ignore_permissions=True)
                except Exception:
                    pass
        frappe.db.commit()

        # 3) Login user
        login_email = _unique_email(email, shop_name)
        # Manager roles so the shop owner can fully run their own shop from the
        # app: create/edit items + prices, adjust stock, and take sales (POS /
        # Sales Invoice). The app scopes what they SEE to their item groups.
        roles = [{"role": r} for r in (
            "Accounts User", "Sales User", "Stock User", "Item Manager",
            "Stock Manager", "Sales Master Manager", "Accounts Manager",
            "Sales Manager", "Purchase Manager")
            if frappe.db.exists("Role", r)]
        user_doc = frappe.get_doc({
            "doctype": "User", "email": login_email,
            "first_name": (shop_name or business_name or "Shop"),
            "send_welcome_email": 0, "enabled": 1,
            "mobile_no": phone or None,
            "roles": roles,
        })
        # Shop owners choose their own (often simple) password. Insert WITHOUT
        # new_password so the site's strength policy isn't triggered, then set
        # the password hash directly.
        user_doc.flags.ignore_password_policy = True
        # Set the password DURING insert (policy ignored) so a simple owner
        # password (e.g. a 4-digit PIN) is reliably stored. Also set the hash
        # directly as a belt-and-suspenders; log instead of swallowing errors.
        if password:
            user_doc.new_password = password
        user_doc.insert(ignore_permissions=True)
        try:
            from frappe.utils.password import update_password
            update_password(login_email, password)
            frappe.db.commit()
        except Exception:
            frappe.log_error(frappe.get_traceback(), 'shop owner pw set')
        frappe.db.commit()

        # 4) Cash account for this company (POS needs it)
        try:
            _ensure_cash_account(company_name)
        except Exception:
            pass

        # 4b) Restaurant: build Menu Courses + Restaurant Menu + Restaurant from
        # the catalog, so this shop is a full restaurant scoped on the shared
        # site. The POS Profile below points at it via custom_restaurant.
        from aidots_hospitality.tenant.starter_data import is_restaurant_type
        restaurant_name = None
        if is_restaurant_type(business_type):
            try:
                restaurant_name = _provision_restaurant_docs(
                    company_name, abbr, shop_name, catalog)
            except Exception:
                frappe.log_error(frappe.get_traceback(),
                                 "restaurant provisioning failed")

        # 5) POS Profile (scoped to this shop + user)
        write_status(token, status="configuring",
                     message="Finalising your shop...")
        pos_name = _unique_pos_name(shop_name)
        cost_center = frappe.db.get_value(
            "Cost Center", {"company": company_name, "is_group": 0}, "name")
        write_off = _company_account(
            company_name, ["Expense Account"], ["Write Off"]) \
            or frappe.db.get_value(
                "Account", {"company": company_name, "root_type": "Expense",
                            "is_group": 0}, "name")
        payments = []
        if frappe.db.exists("Mode of Payment", "Cash"):
            payments = [{"mode_of_payment": "Cash", "default": 1}]
        pos = {
            "doctype": "POS Profile", "name": pos_name,
            "company": company_name, "warehouse": warehouse,
            "currency": "INR", "selling_price_list": price_list,
            "cost_center": cost_center,
            "write_off_account": write_off,
            "write_off_cost_center": cost_center,
            "payments": payments,
            "applicable_for_users": [{"user": login_email}],
            "item_groups": [{"item_group": parent_group}],
        }
        if restaurant_name:
            pos["custom_restaurant"] = restaurant_name
        frappe.get_doc(pos).insert(ignore_permissions=True)
        frappe.db.commit()

        # 6) Default company for the shop's user (best effort)
        try:
            frappe.defaults.set_user_default("company", company_name,
                                             login_email)
        except Exception:
            try:
                frappe.defaults.add_default("company", company_name,
                                            login_email)
            except Exception:
                pass

        # SECURITY: never persist the owner's plain-text password — the app
        # signs them in with the password they typed. Only the login name is
        # stored (not a secret).
        write_status(token, status="ready",
                     message="Your shop is ready",
                     admin_user=login_email,
                     company=company_name, pos_profile=pos_name,
                     item_count=len(catalog.get("items", [])))
    except Exception as e:
        try:
            frappe.db.rollback()
        except Exception:
            pass
        from aidots_hospitality.tenant.api import write_status
        write_status(token, status="failed",
                     message="Could not create shop: {0}".format(str(e)[:200]),
                     error=traceback.format_exc()[-1600:])
