"""Self-service shop registration.

This deployment runs MANY shops on ONE site: register_shop() enqueues a job
that creates a new Company + Warehouse + POS Profile + login User INSIDE the
current site (see shop_in_site.provision_shop_in_site). The app polls
get_provisioning_status() until ready, then logs in with the shop's own user.
"""
import frappe
import json
import os
import re


def _status_dir():
    # Site-local + always writable (fixes the old hardcoded /home/... path).
    d = frappe.get_site_path("prov_status")
    os.makedirs(d, exist_ok=True)
    return d


def _status_path(token):
    return os.path.join(_status_dir(), token.replace("/", "_") + ".json")


def write_status(token, **data):
    p = _status_path(token)
    cur = {}
    if os.path.exists(p):
        try:
            with open(p) as f:
                cur = json.load(f)
        except Exception:
            cur = {}
    cur.update(data)
    with open(p, "w") as f:
        json.dump(cur, f)


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "shop"


def _email_owns_shop(email):
    want = (email or "").strip().lower()
    if not want:
        return False
    d = _status_dir()
    try:
        names = os.listdir(d)
    except Exception:
        return False
    for fn in names:
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                s = json.load(f)
        except Exception:
            continue
        if s.get("status") == "failed":
            continue
        if (s.get("admin_user") or "").strip().lower() == want:
            return True
    return False


@frappe.whitelist(allow_guest=True)
def register_shop(shop_name, business_name, phone, address,
                  password, email=None, gst=None, business_type=None,
                  items=None, tables=None):
    """Kick off creation of a new shop as its OWN independent Frappe site
    (separate database + subdomain). Returns a token to poll."""
    from aidots_hospitality.tenant.provision import (
        site_name_for, BENCH, HOST_SUFFIX)
    shop_name = (shop_name or "").strip()
    business_name = (business_name or shop_name).strip()
    if not (shop_name and password and phone and address):
        frappe.throw("Shop name, phone, address and password are required.")

    if _email_owns_shop(email):
        frappe.throw(
            "This email already runs a shop on Bit2Shop. "
            "Please sign in instead, or register with a different email.")

    # Both Retail AND Restaurant shops get their OWN independent Frappe site
    # (separate subdomain) — the restaurant path just provisions restaurant data
    # (Menu/Courses/Tables) on that new site instead of a retail catalog.
    # Pick a unique subdomain/site for this shop.
    base = _slug(shop_name)
    site = site_name_for(base)
    sites_dir = os.path.join(BENCH, "sites")
    i = 2
    while os.path.exists(os.path.join(sites_dir, site)):
        site = site_name_for("{0}-{1}".format(base, i))
        i += 1

    token = site
    write_status(token, status="queued", shop_name=shop_name, site=site,
                 business_type=business_type or "",
                 url="https://" + site,
                 message="Your shop is queued for creation")

    frappe.enqueue(
        "aidots_hospitality.tenant.provision.provision_site",
        queue="long", timeout=1800, job_name="site-" + site,
        token=token, site=site, shop_name=shop_name,
        business_name=business_name, phone=phone, address=address,
        password=password, email=email, gst=gst,
        business_type=business_type, items=items, tables=tables,
    )
    return {"token": token, "site": site, "status": "queued"}


@frappe.whitelist(allow_guest=True)
def get_provisioning_status(token):
    """Poll the status of a shop creation job."""
    p = _status_path(token)
    if not os.path.exists(p):
        return {"status": "unknown", "message": "No such registration"}
    with open(p) as f:
        data = json.load(f)
    # SECURITY: this endpoint is guest-open (the sign-up page polls it), so it
    # must NEVER echo credentials. The app logs the owner in with the username
    # and password they typed on the form — not anything returned here. Strip
    # both defensively in case an older status file still carries them.
    if isinstance(data, dict):
        data.pop("admin_password", None)
        data.pop("admin_user", None)
    return data


def _digits(v):
    return "".join(ch for ch in str(v or "") if ch.isdigit())


@frappe.whitelist(allow_guest=True)
def resolve_shop(identifier=None):
    """Find a shop's server URL from the owner's phone, email or a shop code, so
    the app can sign in WITHOUT the owner typing a server link. Returns only the
    public URL, shop name and login username — never a password. Rate-limited."""
    ident = (identifier or "").strip()
    if not ident:
        frappe.throw("Enter your phone number, email or shop code.")

    ip = getattr(getattr(frappe.local, "request", None), "remote_addr", "") or "x"
    cache = frappe.cache()
    rkey = "resolve_shop:" + ip
    tries = frappe.utils.cint(cache.get_value(rkey) or 0)
    if tries >= 30:
        frappe.throw("Too many attempts. Please wait a minute and try again.")
    cache.set_value(rkey, tries + 1, expires_in_sec=60)

    want = ident.lower()
    want_digits = _digits(ident)
    want_code = _slug(ident)
    d = _status_dir()
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                s = json.load(f)
        except Exception:
            continue
        if s.get("status") != "ready":
            continue
        email = (s.get("admin_user") or "").strip().lower()
        phone = _digits(s.get("phone"))
        site = (s.get("site") or "").strip().lower()
        code = _slug(s.get("shop_name") or "")
        matched = (
            (want and want == email)
            or (phone and len(want_digits) >= 10 and want_digits[-10:] == phone[-10:])
            or (want and want == site)
            or (want_code and want_code == code)
        )
        if matched:
            return {
                "url": s.get("url") or ("https://" + (s.get("site") or "")),
                "shop_name": s.get("shop_name") or "",
                "login": email,
            }
    frappe.throw(
        "No shop found for that phone, email or code. Please check it, or contact support.")


@frappe.whitelist(allow_guest=True)
def get_business_types(mode=None):
    """List of business types for the app's registration dropdown. When
    `mode` == 'restaurant' the restaurant business types (Restaurant/Cafe/Bar)
    are returned; otherwise the retail types. Reads the Business Type Template
    DocType; falls back to the bundled starter_data.py keys/labels."""
    if (mode or "").strip().lower() == "restaurant":
        # Restaurant-family business types. All provision as a restaurant
        # (tables + kitchen + menu); each ships its own starter catalog
        # (see _RESTAURANT_CATALOGS in starter_data.py).
        return {"types": [
            {"value": "restaurant", "label": "Restaurant", "icon": "🍽️"},
            {"value": "cafe", "label": "Cafe", "icon": "☕"},
            {"value": "bar", "label": "Bar", "icon": "🍸"},
        ]}
    try:
        rows = frappe.get_all(
            "Business Type Template",
            filters={"enabled": 1},
            fields=["`key` as value", "template_name as label", "icon"],
            order_by="creation asc",
        )
    except Exception:
        rows = []
    if rows:
        return {"types": [
            {"value": r.value, "label": r.label, "icon": r.get("icon") or ""}
            for r in rows
        ]}
    # Fallback: bundled catalog keys with title-cased labels.
    from aidots_hospitality.tenant.starter_data import _CATALOGS
    return {"types": [
        {"value": k, "label": k.replace("_", " ").title(), "icon": ""}
        for k in _CATALOGS
    ]}


@frappe.whitelist()
def get_shop_item_groups():
    """Leaf item groups (including descendants) that the logged-in user's POS
    Profile is scoped to. The retail item list is filtered to these so each
    shop only sees its OWN products on a shared site. Empty list => no scoping
    (show everything), e.g. for Administrator / unscoped profiles."""
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if not prof:
        return {"item_groups": []}
    # Read the child rows straight off the doc so we don't depend on the child
    # DocType's exact name (varies by ERPNext version).
    doc = frappe.get_doc("POS Profile", prof)
    roots = [r.item_group for r in getattr(doc, "item_groups", [])
             if getattr(r, "item_group", None)]
    if not roots:
        return {"item_groups": []}
    groups = set()
    for g in roots:
        node = frappe.db.get_value(
            "Item Group", g, ["lft", "rgt"], as_dict=True)
        if node and node.get("lft") is not None:
            desc = frappe.get_all(
                "Item Group",
                filters={"lft": [">=", node.lft], "rgt": ["<=", node.rgt]},
                pluck="name")
            groups.update(desc or [g])
        else:
            groups.add(g)
    return {"item_groups": sorted(groups)}


@frappe.whitelist()
def list_shops():
    """Admin view: every shop site created on this bench (each is its own
    independent Frappe site + database). Reads the bench's sites directory."""
    from aidots_hospitality.tenant.provision import BENCH
    base = os.path.join(BENCH, "sites")
    infra = {"assets", "apps.txt", "common_site_config.json", "logs",
             "apps.json"}
    shops = []
    for d in sorted(os.listdir(base)):
        if d in infra or d.startswith("."):
            continue
        if os.path.isfile(os.path.join(base, d, "site_config.json")):
            shops.append(d)
    return {
        "count": len(shops),
        "sites": shops,
        "urls": ["https://" + s for s in shops],
    }


@frappe.whitelist()
def get_shop_context():
    """Warehouse + company + stock accounts for the logged-in user's shop, so
    the app uses this shop's own warehouse/accounts (not a hardcoded one) for
    stock adjustments."""
    ctx = {"company": None, "warehouse": None,
           "stock_adjustment_account": None, "opening_account": None}
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if not prof:
        return ctx
    pos = frappe.get_doc("POS Profile", prof)
    ctx["company"] = pos.company
    ctx["warehouse"] = pos.warehouse
    if pos.company:
        ctx["stock_adjustment_account"] = frappe.db.get_value(
            "Account", {"company": pos.company,
                        "account_name": "Stock Adjustment", "is_group": 0},
            "name")
        ctx["opening_account"] = frappe.db.get_value(
            "Account", {"company": pos.company,
                        "account_name": "Temporary Opening", "is_group": 0},
            "name")
    return ctx


@frappe.whitelist()
def get_shop_items():
    """Retail items for the logged-in user's shop (scoped to its POS-profile
    item groups), with selling price. Runs with elevated read so shop users
    don't need direct permission on Item / Item Price."""
    groups = get_shop_item_groups().get("item_groups", [])
    if not groups:
        return {"items": []}
    price_list = frappe.db.get_value(
        "Price List", {"selling": 1, "name": "Standard Selling"}, "name") \
        or frappe.db.get_value("Price List", {"selling": 1}, "name") \
        or "Standard Selling"
    _hc = frappe.db.has_column("Item", "custom_pos_code")
    items = frappe.get_all(
        "Item",
        filters={"disabled": 0, "item_group": ["in", groups],
                 "has_variants": 0},
        fields=["name as item_code", "item_name", "item_group", "description",
                "image", "stock_uom", "brand", "standard_rate"]
        + (["custom_pos_code"] if _hc else []),
        limit_page_length=0, ignore_permissions=True)
    prices = {}
    for p in frappe.get_all(
            "Item Price",
            filters={"price_list": price_list, "selling": 1},
            fields=["item_code", "price_list_rate"],
            limit_page_length=0, ignore_permissions=True):
        prices[p.item_code] = p.price_list_rate
    out = []
    for it in items:
        code = it.get("item_code")
        out.append({
            "item_code": code,
            "item_name": it.get("item_name") or code,
            "item_group": it.get("item_group"),
            "description": it.get("description"),
            "image": it.get("image"),
            "brand": it.get("brand"),
            "stock_uom": it.get("stock_uom"),
            "rate": prices.get(code, it.get("standard_rate") or 0),
            "pos_code": it.get("custom_pos_code") or "",
        })
    return {"items": out}


@frappe.whitelist(allow_guest=True)
def get_starter_catalog(business_type):
    """Preview the starter catalog for a business type. Reads from the
    Business Type Template DocType when present, else falls back to the
    bundled starter_data.py. New shops always start with 0 stock."""
    key = (business_type or "").strip().lower()
    tmpl = None
    try:
        tmpl = frappe.db.get_value(
            "Business Type Template", {"key": key, "enabled": 1}, "name")
    except Exception:
        tmpl = None
    if tmpl:
        doc = frappe.get_doc("Business Type Template", tmpl)
        items, cats, brands = [], [], []
        for it in doc.starter_items:
            c = (it.category or "").strip()
            b = (it.brand or "").strip()
            if c and c not in cats:
                cats.append(c)
            if b and b not in brands:
                brands.append(b)
            items.append({"name": it.item_name, "category": c, "brand": b,
                          "rate": it.rate, "stock": 0})
        return {"categories": cats, "brands": brands, "items": items}
    # Fallback: bundled Python catalog (handles retail AND restaurant types).
    from aidots_hospitality.tenant.starter_data import get_starter_data_any
    data = get_starter_data_any(business_type) or {}
    items = [
        {"name": n, "category": c, "brand": b or "",
         "rate": r, "stock": 0}
        for (n, c, b, r, s) in data.get("items", [])
    ]
    return {
        "categories": data.get("categories", []),
        "brands": data.get("brands", []),
        "items": items,
    }


@frappe.whitelist()
def list_all_shops(kind=None):
    """Central registry (JSON): every shop/restaurant provisioned via this
    coordinator, read from the provisioning status files. `kind='restaurant'`
    returns only restaurants. Each shop is its own site (retail model).

    ADMIN-ONLY: this is an internal Bit2Sky tool. It must never be reachable
    without a server administrator session."""
    if "System Manager" not in frappe.get_roles():
        frappe.throw("Not permitted", frappe.PermissionError)
    from aidots_hospitality.tenant.starter_data import is_restaurant_type
    d = _status_dir()
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                s = json.load(f)
        except Exception:
            continue
        if s.get("status") != "ready":
            continue
        name = (s.get("shop_name") or s.get("company") or "").strip()
        if not name or name.lower().startswith("ztest"):
            continue  # skip test artifacts
        company = s.get("company") or ""
        bt = s.get("business_type") or ""
        # A shop is a restaurant if its type says so, OR (for shop-in-site ones
        # on THIS coordinator) a Restaurant with that company exists here.
        is_rest = bool(is_restaurant_type(bt))
        if not is_rest and company and frappe.db.exists("Restaurant", company):
            is_rest = True
        out.append({
            "name": name,
            "url": s.get("url") or "",
            "admin_user": s.get("admin_user") or "Administrator",
            # SECURITY: plain-text passwords are never stored or returned.
            "business_type": bt or ("restaurant" if is_rest else ""),
            "is_restaurant": 1 if is_rest else 0,
            "company": company,
        })
    if (kind or "").lower() == "restaurant":
        out = [x for x in out if x["is_restaurant"]]
    elif (kind or "").lower() == "retail":
        out = [x for x in out if not x["is_restaurant"]]
    out.sort(key=lambda x: (0 if x["is_restaurant"] else 1, x["name"].lower()))
    return {"count": len(out), "shops": out}


@frappe.whitelist()
def shops_registry(kind=None):
    """Central registry (styled HTML page): all shops/restaurants with login +
    links, so everything is visible from one place. Open in a browser.

    ADMIN-ONLY: internal Bit2Sky tool — never reachable without a server
    administrator session."""
    if "System Manager" not in frappe.get_roles():
        frappe.throw("Not permitted", frappe.PermissionError)
    data = list_all_shops(kind=kind)
    shops = data["shops"]
    rests = [s for s in shops if s["is_restaurant"]]
    retails = [s for s in shops if not s["is_restaurant"]]

    def esc(x):
        return frappe.utils.escape_html(str(x or ""))

    def cards(items):
        if not items:
            return ('<div class="empty">No shops yet.</div>')
        out = []
        for s in items:
            url = s["url"] or ""
            rest = s["is_restaurant"]
            back = (url + "/app/restaurant") if rest else (url + "/app/item")
            btn = ('<a class="btn" href="{0}" target="_blank">Open backend '
                   '&rarr;</a>'.format(esc(back))) if url else \
                  '<span class="btn disabled">Shared site</span>'
            badge = ('<span class="badge rest">Restaurant</span>' if rest
                     else '<span class="badge retail">Retail</span>')
            site = esc(url) if url else "Shared site (easypos-erp)"
            out.append(
                '<div class="card">'
                '  <div class="chead"><span class="cname">{name}</span>{badge}</div>'
                '  <div class="krow"><span class="k">Site</span>'
                '<span class="v mono">{site}</span></div>'
                '  <div class="krow"><span class="k">Username</span>'
                '<span class="v mono">{user}</span></div>'
                '  {btn}'
                '</div>'.format(name=esc(s["name"]), badge=badge, site=site,
                                user=esc(s["admin_user"]), btn=btn))
        return "".join(out)

    # NOTE: this is a FRAGMENT rendered inside Frappe's web-page template
    # (respond_as_web_page) so it displays in the browser (not downloaded). All
    # styles are scoped under #reg so they don't clash with Frappe's own CSS.
    html = """<style>
  .container{max-width:1200px !important;}
  .page_content,.page-content,.page-card,main{max-width:none !important;
     box-shadow:none !important;border:none !important;background:transparent !important;}
  #reg{ --accent:#C1663F; --accent2:#a8552f; --card:#fff; --ink:#2b2620;
        --ink2:#7a726a; --line:#ece5de; color:var(--ink);
        font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;}
  #reg .top{display:flex;align-items:center;gap:14px;margin-bottom:6px;}
  #reg .logo{width:40px;height:40px;border-radius:9px;background:var(--accent);
        color:#fff;display:grid;place-items:center;font-weight:800;font-size:20px;}
  #reg h1{font-size:26px;margin:0;font-weight:800;letter-spacing:-.3px;}
  #reg .sub{color:var(--ink2);margin:6px 0 22px;font-size:14px;max-width:640px;}
  #reg .chips{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 8px;}
  #reg .chip{background:#fff;border:1px solid var(--line);border-radius:999px;
        padding:8px 16px;font-size:13px;font-weight:600;}
  #reg .chip b{color:var(--accent);font-size:15px;}
  #reg h2{font-size:14px;text-transform:uppercase;letter-spacing:.8px;
     color:var(--ink2);margin:34px 0 14px;font-weight:700;}
  #reg .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));
        gap:18px;}
  #reg .card{background:var(--card);border:1px solid var(--line);border-radius:14px;
        padding:18px 18px 16px;box-shadow:0 1px 3px rgba(0,0,0,.04);}
  #reg .chead{display:flex;align-items:center;justify-content:space-between;
         margin-bottom:12px;gap:10px;}
  #reg .cname{font-size:18px;font-weight:700;color:var(--ink);}
  #reg .badge{font-size:11px;font-weight:700;padding:4px 10px;border-radius:999px;
         white-space:nowrap;}
  #reg .badge.rest{background:#fbe9df;color:#b4531f;}
  #reg .badge.retail{background:#e6efe7;color:#3f7a4a;}
  #reg .krow{display:flex;justify-content:space-between;gap:12px;padding:7px 0;
        border-top:1px dashed var(--line);font-size:13px;}
  #reg .k{color:var(--ink2);}
  #reg .v{text-align:right;word-break:break-all;color:var(--ink);}
  #reg .mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;}
  #reg .pass{color:var(--accent2);font-weight:700;}
  #reg .btn{display:inline-block;margin-top:14px;background:var(--accent);color:#fff !important;
       text-decoration:none;padding:9px 16px;border-radius:9px;font-weight:600;font-size:13px;}
  #reg .btn:hover{background:var(--accent2);}
  #reg .btn.disabled{background:#eee;color:#999 !important;pointer-events:none;}
  #reg .empty{color:var(--ink2);padding:24px;background:#fff;
         border:1px dashed var(--line);border-radius:12px;text-align:center;}
</style>
<div id="reg">
  <div class="top"><div class="logo">E</div><h1>Shops &amp; Restaurants</h1></div>
  <div class="sub">Every shop is its own independent site. Open a backend to
     manage that shop, or use the login below to sign in from the app.</div>
  <div class="chips">
    <span class="chip">Total <b>[[TOTAL]]</b></span>
    <span class="chip">Restaurants <b>[[NR]]</b></span>
    <span class="chip">Retail <b>[[NT]]</b></span>
  </div>
  <h2>Restaurants ([[NR]])</h2>
  <div class="grid">[[RCARDS]]</div>
  <h2>Retail ([[NT]])</h2>
  <div class="grid">[[TCARDS]]</div>
</div>"""
    html = (html.replace("[[TOTAL]]", str(len(shops)))
                .replace("[[NR]]", str(len(rests)))
                .replace("[[NT]]", str(len(retails)))
                .replace("[[RCARDS]]", cards(rests))
                .replace("[[TCARDS]]", cards(retails)))

    frappe.respond_as_web_page("&nbsp;", html, indicator_color=None)


def _shop_company():
    """The company for the logged-in user's shop (via POS Profile)."""
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if prof:
        c = frappe.db.get_value("POS Profile", prof, "company")
        if c:
            return c
    return frappe.db.get_value("Global Defaults", "Global Defaults",
                               "default_company") or frappe.db.get_value(
        "Company", {}, "name")


def _ensure_logo_field():
    if not frappe.db.has_column("Company", "custom_shop_logo"):
        try:
            frappe.get_doc({
                "doctype": "Custom Field", "dt": "Company",
                "fieldname": "custom_shop_logo", "label": "Shop Logo (POS)",
                "fieldtype": "Small Text", "insert_after": "company_name",
                "read_only": 1,
            }).insert(ignore_permissions=True)
        except Exception:
            pass


@frappe.whitelist()
def set_shop_logo(file_url):
    """Persist the shop's receipt logo URL on the Company, so EVERY device for
    this shop shows it (and it survives app reinstall / data reset). Called
    right after the logo file is uploaded."""
    file_url = (file_url or "").strip()
    if not file_url:
        frappe.throw("file_url is required")
    # Per-branch: store the logo on the ACTIVE outlet (Restaurant.image), so each
    # branch can have its own receipt logo. Falls back to the Company for retail
    # / single-shop sites that have no Restaurant.
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import (
            current_outlet_for_write,
        )
        restaurant = current_outlet_for_write()
    except Exception:
        restaurant = None
    if restaurant:
        frappe.db.set_value("Restaurant", restaurant, "image", file_url)
        frappe.db.commit()
        return {"restaurant": restaurant, "logo": file_url}
    company = _shop_company()
    if not company:
        frappe.throw("No company found for this shop")
    _ensure_logo_field()
    frappe.db.set_value("Company", company, "custom_shop_logo", file_url)
    frappe.db.commit()
    return {"company": company, "logo": file_url}


@frappe.whitelist()
def get_shop_logo():
    """Return this shop's saved receipt-logo URL (absolute), or empty."""
    # Per-branch: prefer the ACTIVE outlet's (Restaurant.image) logo; fall back to
    # the Company logo for retail / single-shop / All-branches.
    logo = None
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import (
            outlet_filter,
        )
        restaurant = outlet_filter()
        if restaurant:
            logo = frappe.db.get_value("Restaurant", restaurant, "image")
    except Exception:
        pass
    if not logo:
        company = _shop_company()
        if company and frappe.db.has_column("Company", "custom_shop_logo"):
            logo = frappe.db.get_value("Company", company, "custom_shop_logo")
    if logo and not str(logo).startswith("http"):
        host = frappe.utils.get_url()
        logo = host.rstrip("/") + "/" + str(logo).lstrip("/")
    return {"logo": logo or ""}


@frappe.whitelist()
def add_shop_item(item_name, item_group=None, selling_rate=0, uom="Nos"):
    """Create a NEW retail item for THIS shop (e.g. a new product a supplier
    just sent), scoped so it shows in the shop's POS. If a brand-new category
    is given, it is created AND added to the shop's POS Profile item groups so
    get_shop_items includes it. Returns the item so it can be dropped straight
    into a purchase."""
    item_name = (item_name or "").strip()
    if not item_name:
        frappe.throw("Item name is required")
    try:
        selling_rate = float(selling_rate or 0)
    except (TypeError, ValueError):
        selling_rate = 0
    uom = (uom or "Nos").strip() or "Nos"

    shop_groups = get_shop_item_groups().get("item_groups", [])
    grp = (item_group or "").strip()

    # Resolve the POS Profile so a new category can be added to its scope.
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")

    if grp and not frappe.db.exists("Item Group", grp):
        try:
            frappe.get_doc({
                "doctype": "Item Group", "item_group_name": grp,
                "parent_item_group": "All Item Groups", "is_group": 0,
            }).insert(ignore_permissions=True)
        except Exception:
            grp = ""
        # Add the new category to this shop's POS Profile ONLY if the profile
        # already scopes by item groups. An EMPTY item_groups means "show all
        # items", so appending would wrongly restrict the shop to just this new
        # group and hide every existing item.
        if grp and prof:
            try:
                p = frappe.get_doc("POS Profile", prof)
                existing = [r.item_group for r in getattr(p, "item_groups", [])]
                if existing and grp not in existing:
                    p.append("item_groups", {"item_group": grp})
                    p.save(ignore_permissions=True)
            except Exception:
                pass

    if not grp:
        grp = (shop_groups[0] if shop_groups else
               (frappe.db.get_value("Item Group", {"is_group": 0}, "name")
                or "All Item Groups"))

    code = item_name
    if not frappe.db.exists("Item", code):
        frappe.get_doc({
            "doctype": "Item", "item_code": code, "item_name": item_name,
            "item_group": grp, "stock_uom": uom, "is_stock_item": 1,
            "standard_rate": selling_rate,
        }).insert(ignore_permissions=True)

    if selling_rate:
        try:
            if not frappe.db.exists("Item Price",
                                    {"item_code": code,
                                     "price_list": "Standard Selling"}):
                frappe.get_doc({
                    "doctype": "Item Price", "item_code": code,
                    "price_list": "Standard Selling",
                    "price_list_rate": selling_rate, "selling": 1,
                }).insert(ignore_permissions=True)
        except Exception:
            pass

    frappe.db.commit()
    return {"item_code": code, "item_name": item_name,
            "item_group": grp, "rate": selling_rate}


@frappe.whitelist()
def ensure_group_in_scope(item_group):
    """Make sure `item_group` is in the logged-in shop's POS Profile item-group
    filter, so an item created in a new category actually shows in the POS /
    inventory (get_shop_items filters by these groups). No-op for the root
    'All Item Groups'. Appends only when the profile already scopes (non-empty)."""
    item_group = (item_group or "").strip()
    if not item_group or item_group == "All Item Groups":
        return {"added": False}
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if not prof:
        return {"added": False}
    p = frappe.get_doc("POS Profile", prof)
    existing = [r.item_group for r in getattr(p, "item_groups", [])]
    if existing and item_group not in existing:
        p.append("item_groups", {"item_group": item_group})
        p.save(ignore_permissions=True)
        frappe.db.commit()
        return {"added": True, "groups": existing + [item_group]}
    return {"added": False, "groups": existing}


def _ensure_restaurant_upi_field():
    """Per-branch UPI field on Restaurant (created once)."""
    if not frappe.db.has_column("Restaurant", "custom_upi_id"):
        # Elevate: creating a Custom Field needs System Manager perms, else a
        # shop user hits "no doctype access for Custom Field" when saving UPI on
        # a shop whose field was not pre-created.
        _orig = frappe.session.user
        try:
            frappe.set_user("Administrator")
            from frappe.custom.doctype.custom_field.custom_field import create_custom_field
            create_custom_field("Restaurant", {
                "fieldname": "custom_upi_id", "label": "UPI ID (POS)",
                "fieldtype": "Data", "insert_after": "gstin",
            })
            frappe.db.commit()
        except Exception:
            pass
        finally:
            frappe.set_user(_orig)


def _pos_profile_for_user():
    user = frappe.session.user
    prof = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if not prof:
        _p = frappe.get_all("POS Profile", limit=1, pluck="name")
        prof = _p[0] if _p else None
    return prof


@frappe.whitelist()
def get_shop_upi():
    """UPI ID (VPA) for this shop's checkout payment QR. PER-BRANCH (the active
    outlet's Restaurant.custom_upi_id); falls back to the shop POS Profile for
    retail / single-shop / All-branches so existing shops keep working."""
    upi = ""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        r = outlet_filter()
        if r and frappe.db.has_column("Restaurant", "custom_upi_id"):
            upi = frappe.db.get_value("Restaurant", r, "custom_upi_id") or ""
    except Exception:
        pass
    if not upi and frappe.db.has_column("Restaurant", "custom_upi_id"):
        try:
            rests = frappe.get_all("Restaurant", pluck="name", limit=2)
            if len(rests) == 1:
                upi = frappe.db.get_value("Restaurant", rests[0], "custom_upi_id") or ""
        except Exception:
            pass
    if not upi:
        prof = _pos_profile_for_user()
        if prof and frappe.db.has_column("POS Profile", "custom_upi_id"):
            upi = frappe.db.get_value("POS Profile", prof, "custom_upi_id") or ""
    return {"upi_id": upi}


@frappe.whitelist()
def set_shop_upi(upi_id=None):
    """Save the UPI ID (VPA) on the ACTIVE branch (Restaurant.custom_upi_id), so
    each branch can have its own checkout QR. Falls back to the shop POS Profile
    for retail / single-shop sites with no Restaurant."""
    upi_id = (upi_id or "").strip()
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import current_outlet_for_write
        r = current_outlet_for_write()
    except Exception:
        r = None
    if r:
        _ensure_restaurant_upi_field()
        frappe.db.set_value("Restaurant", r, "custom_upi_id", upi_id)
        frappe.db.commit()
        return {"upi_id": upi_id, "restaurant": r}
    prof = _pos_profile_for_user()
    if not prof:
        frappe.throw("No POS Profile found for this shop")
    if not frappe.db.has_column("POS Profile", "custom_upi_id"):
        frappe.throw("UPI field not available on POS Profile")
    frappe.db.set_value("POS Profile", prof, "custom_upi_id", upi_id)
    frappe.db.commit()
    return {"upi_id": upi_id}


@frappe.whitelist()
def get_shop_receipt_profile():
    """Name/address/phone/GSTIN for the ACTIVE branch's receipt header, so each
    branch prints its own details. Empty when there is no active branch."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        r = outlet_filter()
    except Exception:
        r = None
    if not r:
        return {"name": "", "address": "", "phone": "", "gstin": ""}
    d = frappe.db.get_value(
        "Restaurant", r,
        ["address_line_1", "phone", "gstin", "tax_id"], as_dict=True) or {}
    return {
        "name": r,
        "address": d.get("address_line_1") or "",
        "phone": d.get("phone") or "",
        "gstin": d.get("gstin") or d.get("tax_id") or "",
    }


@frappe.whitelist()
def set_shop_receipt_profile(address=None, phone=None, gstin=None):
    """Save the ACTIVE branch's receipt address/phone/GSTIN (Restaurant fields),
    so the printed receipt shows that branch's details."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import current_outlet_for_write
        r = current_outlet_for_write()
    except Exception:
        r = None
    if not r:
        frappe.throw("No branch found for this shop")
    vals = {}
    if address is not None:
        vals["address_line_1"] = (address or "").strip()
    if phone is not None:
        vals["phone"] = (phone or "").strip()
    if gstin is not None:
        g = (gstin or "").strip()
        vals["gstin"] = g
        vals["tax_id"] = g
    if vals:
        frappe.db.set_value("Restaurant", r, vals)
        frappe.db.commit()
    return {"restaurant": r,
            "address": vals.get("address_line_1", ""),
            "phone": vals.get("phone", ""),
            "gstin": vals.get("gstin", "")}


# ===========================================================================
# Email OTP verification for shop registration (free: frappe.sendmail + SMTP).
# Codes live in Redis cache with expiry + rate limit; nothing is stored in the DB.
# Both endpoints are guest-accessible because registration happens pre-login.
# ===========================================================================

_OTP_TTL_SEC = 600          # a code is valid for 10 minutes
_OTP_RESEND_GAP_SEC = 30    # min gap between two sends to the same email
_OTP_MAX_SENDS_HR = 20       # max OTP emails per hour per address
_OTP_MAX_ATTEMPTS = 5       # max wrong guesses before the code is burned


def _otp_key(email):
    return "easypos_email_otp:" + (email or "").strip().lower()


def _otp_sends_key(email):
    return "easypos_email_otp_sends:" + (email or "").strip().lower()


def _valid_email(email):
    import re
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", (email or "").strip()))


@frappe.whitelist(allow_guest=True)
def request_email_otp(email):
    """Generate a 6-digit code, cache it (10-min expiry) and email it. Rate
    limited to protect against abuse."""
    import json as _json
    import random
    import time
    email = (email or "").strip().lower()
    if not _valid_email(email):
        frappe.throw("Enter a valid email address.")

    cache = frappe.cache()

    # hourly send cap
    sends = frappe.utils.cint(cache.get_value(_otp_sends_key(email)) or 0)
    if sends >= _OTP_MAX_SENDS_HR:
        frappe.throw("Too many OTP requests for this email. Try again later.")

    # resend cool-down
    raw = cache.get_value(_otp_key(email))
    if raw:
        try:
            prev = _json.loads(raw)
            if time.time() - float(prev.get("ts", 0)) < _OTP_RESEND_GAP_SEC:
                frappe.throw("Please wait a few seconds before requesting another code.")
        except frappe.ValidationError:
            raise
        except Exception:
            pass

    code = "%06d" % random.randint(0, 999999)

    subject = "Your Bit2Shop verification code"
    message = (
        "<p>Your Bit2Shop email verification code is:</p>"
        "<p style='font-size:28px;font-weight:bold;letter-spacing:6px'>{0}</p>"
        "<p>This code expires in 10 minutes. If you did not request it, "
        "please ignore this email.</p>"
    ).format(code)
    # Send AS "Bit2Shop" so the activation email never shows the old EasyPOS
    # name. Reuse the configured outgoing address; only the display name changes.
    out_email = frappe.db.get_value("Email Account", {"default_outgoing": 1}, "email_id")
    sender = "Bit2Shop <{0}>".format(out_email) if out_email else None
    try:
        frappe.sendmail(recipients=[email], sender=sender, subject=subject,
                        message=message, now=True)
    except Exception:
        # Email isn't configured (no outgoing Email Account) or SMTP failed.
        # Don't set the resend cooldown for a code that never went out — give a
        # clear, honest error instead of the misleading "wait a few seconds".
        frappe.log_error(frappe.get_traceback(), "OTP sendmail failed")
        frappe.throw(
            "Email isn't set up for this shop yet, so we couldn't send the code. "
            "Please ask the admin to configure an outgoing email account.")

    # Only NOW (send succeeded) record the code + cooldown.
    payload = _json.dumps({"code": code, "attempts": 0, "ts": time.time()})
    cache.set_value(_otp_key(email), payload, expires_in_sec=_OTP_TTL_SEC)
    cache.set_value(_otp_sends_key(email), sends + 1, expires_in_sec=3600)
    return {"status": "sent", "expires_in": _OTP_TTL_SEC}


@frappe.whitelist(allow_guest=True)
def verify_email_otp(email, code):
    """Check a code against the cached OTP. Burns the code on success or after
    too many wrong attempts."""
    import json as _json
    email = (email or "").strip().lower()
    code = (code or "").strip()
    cache = frappe.cache()

    raw = cache.get_value(_otp_key(email))
    if not raw:
        frappe.throw("Code expired. Please request a new OTP.")
    try:
        data = _json.loads(raw)
    except Exception:
        cache.delete_value(_otp_key(email))
        frappe.throw("Code expired. Please request a new OTP.")

    attempts = frappe.utils.cint(data.get("attempts", 0))
    if attempts >= _OTP_MAX_ATTEMPTS:
        cache.delete_value(_otp_key(email))
        frappe.throw("Too many wrong attempts. Please request a new OTP.")

    if code != data.get("code"):
        data["attempts"] = attempts + 1
        cache.set_value(_otp_key(email), _json.dumps(data), expires_in_sec=_OTP_TTL_SEC)
        frappe.throw("Invalid code. Please try again.")

    # success: burn the code + drop a short-lived "verified" marker
    cache.delete_value(_otp_key(email))
    cache.set_value("easypos_email_ok:" + email, "1", expires_in_sec=1800)
    return {"status": "verified"}


@frappe.whitelist(allow_guest=True)
def reset_password_with_otp(email, otp=None, new_password=None):
    """Forgot-password: verify the email OTP, then set a new password for the
    user on THIS site. Guest-accessible; the OTP (sent to the real inbox) is the
    security control. Reuses request_email_otp / verify_email_otp."""
    email = (email or "").strip().lower()
    otp = (otp or "").strip()
    new_password = (new_password or "").strip()
    if not _valid_email(email):
        frappe.throw("Enter a valid email address.")
    if len(new_password) < 4:
        frappe.throw("Password must be at least 4 digits.")
    cache = frappe.cache()
    # Accept a recent "verified" marker, else verify the code now (throws if bad).
    if not cache.get_value("easypos_email_ok:" + email):
        verify_email_otp(email, otp)
    # Find the user on this site by email (exact docname, else by email field).
    name = email if frappe.db.exists("User", email) else frappe.db.get_value(
        "User", {"email": email}, "name")
    if not name or name in ("Administrator", "Guest"):
        frappe.throw("No account found for this email on this shop.")
    u = frappe.get_doc("User", name)
    u.flags.ignore_password_policy = True
    u.new_password = new_password
    u.save(ignore_permissions=True)
    try:
        from frappe.utils.password import update_password
        update_password(name, new_password)
        frappe.db.commit()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "reset_password_with_otp")
    cache.delete_value("easypos_email_ok:" + email)
    return {"status": "reset", "user": name}
