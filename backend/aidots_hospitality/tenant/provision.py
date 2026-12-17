"""Background worker that actually creates a new shop site.

Strategy: clone the known-good template site (fast + reliable) instead of a
fresh ERPNext install + setup wizard. The template already has a Company, POS
Profile, warehouses and accounts, so the new shop is immediately usable.
After cloning we rename the company, wipe the template's transactional data,
set the shop's own details, and set the admin password.
"""
import frappe
import json
import os
import subprocess

# --- Azure production environment -------------------------------------------
BENCH = "/home/azureuser/frappe-bench"
BENCH_BIN = "/usr/local/bin/bench"
TEMPLATE_SITE = "retail-base.20-244-105-64.sslip.io"  # clean India/INR base
HOST_SUFFIX = ".20-244-105-64.sslip.io"          # sslip.io wildcard → server IP
CERT_EMAIL = "admin@easypos.shop"
# Frappe serves ALL sites from ONE nginx block, so HTTPS uses ONE SAN cert that
# covers every site's domain. Each new shop EXPANDS this cert (never a separate
# one — separate certs on the shared block break the other sites' TLS).
MAIN_CERT = "easypos-erp.centralindia.cloudapp.azure.com"


def site_name_for(slug):
    """Full multi-tenant site host for a shop slug (its own Frappe site)."""
    return (slug or "shop") + HOST_SUFFIX


def _run(args, timeout=1800):
    return subprocess.run(args, cwd=BENCH, capture_output=True, text=True,
                          timeout=timeout)


def _sudo(args, timeout=300):
    return subprocess.run(["sudo"] + args, cwd=BENCH, capture_output=True,
                          text=True, timeout=timeout)


def _send_welcome_email(email, shop_name, url, username, password):
    """Send the new shop owner their login details. Runs on the control site,
    which has outgoing email configured (common_site_config SMTP)."""
    shop = frappe.utils.escape_html(shop_name or "your shop")
    subject = "Welcome to EasyPOS \u2014 your shop is ready"
    message = (
        "<div style='font-family:Arial,Helvetica,sans-serif;color:#241f1b'>"
        "<h2 style='color:#8B4513;margin:0 0 6px'>Welcome to EasyPOS \U0001F389</h2>"
        "<p>Your shop <b>{shop}</b> is ready. Use these details to sign in:</p>"
        "<table cellpadding='7' style='border-collapse:collapse;font-size:14px;"
        "background:#f7ece1;border-radius:8px'>"
        "<tr><td style='color:#6b635b'>Shop link</td>"
        "<td><b>{url}</b></td></tr>"
        "<tr><td style='color:#6b635b'>Username</td>"
        "<td><b>{user}</b></td></tr>"
        "<tr><td style='color:#6b635b'>Password</td>"
        "<td><b>{pw}</b></td></tr>"
        "</table>"
        "<p style='font-size:13px;color:#6b635b'>Open the EasyPOS app, enter the "
        "shop link as the server, then sign in with the username and password "
        "above.</p>"
        "<p style='font-size:12.5px;color:#9a9088'>Keep this email safe. You can "
        "change your password anytime from the app &rarr; \u201CForgot "
        "password?\u201D</p>"
        "<p style='font-size:12.5px;color:#9a9088'>\u2014 Team EasyPOS</p>"
        "</div>"
    ).format(shop=shop, url=url, user=username, pw=password)
    frappe.sendmail(recipients=[email], subject=subject, message=message,
                    now=True)


def provision_site(token, site, shop_name, business_name, phone, address,
                   password, email=None, gst=None, business_type=None,
                   items=None, tables=None):
    from aidots_hospitality.tenant.api import write_status
    try:
        root_pw = frappe.conf.get("root_password")
        if not root_pw:
            write_status(token, status="failed",
                         message="Server not configured (no root password)")
            return

        # 1) Fresh backup of the template so the clone is current
        write_status(token, status="creating",
                     message="Preparing your shop template…")
        _run(["bench", "--site", TEMPLATE_SITE, "backup"], timeout=600)

        # Locate the newest template backup .sql.gz
        bkp_dir = os.path.join(BENCH, "sites", TEMPLATE_SITE, "private", "backups")
        sqls = sorted(
            [os.path.join(bkp_dir, f) for f in os.listdir(bkp_dir)
             if f.endswith("-database.sql.gz")],
            key=os.path.getmtime, reverse=True)
        if not sqls:
            write_status(token, status="failed",
                         message="Template backup not found")
            return
        source_sql = sqls[0]

        # 2) Create the NEW INDEPENDENT SITE (own database) from the template
        # backup (clone). --source_sql must be LAST (it greedily consumes the
        # next token in this Frappe version).
        write_status(token, status="creating",
                     message="Creating your shop site…")
        r = _run([
            BENCH_BIN, "new-site", site,
            "--no-mariadb-socket",
            "--db-root-password", root_pw,
            "--admin-password", password,
            "--source_sql", source_sql,
        ], timeout=1500)
        if r.returncode != 0:
            write_status(token, status="failed",
                         message="Could not create the shop site",
                         error=(r.stderr or r.stdout)[-2000:])
            return

        # Restored DB carries the template's admin password — reset to the
        # shop's chosen password so they can log in.
        _run([BENCH_BIN, "--site", site, "set-admin-password", password],
             timeout=180)

        # 3) Configure the shop on the new site (brand + details + clean data +
        # seed the chosen starter catalog).
        write_status(token, status="configuring",
                     message="Setting up your shop details…")
        cfg = json.dumps({
            "shop_name": shop_name, "business_name": business_name,
            "phone": phone, "address": address,
            "email": email or "", "password": password, "gst": gst or "",
            "business_type": business_type or "",
            "custom_items": (json.loads(items) if isinstance(items, str)
                             and items.strip() else (items or None)),
            "tables": tables,
        })
        _run([
            BENCH_BIN, "--site", site, "execute",
            "aidots_hospitality.tenant.provision.bootstrap_retail_shop",
            "--kwargs", json.dumps({"cfg": cfg}),
        ], timeout=600)

        # 4) Publish. Regenerate nginx so the new site is in the shared server
        # block, reload, and restart web workers so they serve it. Then EXPAND
        # the single SAN cert to cover EVERY site (existing + new) and install
        # it on the shared block — this keeps all sites' HTTPS working.
        write_status(token, status="configuring",
                     message="Publishing your shop online…")
        _run([BENCH_BIN, "setup", "nginx", "--yes"], timeout=180)
        _sudo(["systemctl", "reload", "nginx"], timeout=60)
        _sudo(["supervisorctl", "restart", "frappe-bench-web:"], timeout=120)

        # Enumerate every real site (has a site_config.json) for the SAN cert.
        sites_dir = os.path.join(BENCH, "sites")
        domains = [d for d in os.listdir(sites_dir)
                   if os.path.isfile(
                       os.path.join(sites_dir, d, "site_config.json"))]
        cert_args = [
            "certbot", "--nginx", "--cert-name", MAIN_CERT, "--expand",
            "--non-interactive", "--agree-tos", "-m", CERT_EMAIL, "--redirect",
        ]
        for d in domains:
            cert_args += ["-d", d]
        cert = _sudo(cert_args, timeout=400)
        _sudo(["systemctl", "reload", "nginx"], timeout=60)
        scheme = "https" if cert.returncode == 0 else "http"
        url = "{0}://{1}".format(scheme, site)

        owner_login = email.strip() if (email and email.strip()) \
            else "Administrator"
        # SECURITY: never persist the owner's plain-text password to disk. The
        # app signs the owner in with the password THEY typed on the form, so
        # the server neither stores nor echoes it. Only the login name is kept
        # (not a secret) so the admin registry can show who owns a shop.
        write_status(token, status="ready",
                     message="Your shop is ready",
                     site=site, url=url,
                     admin_user=owner_login)

        try:
            from aidots_hospitality.licensing.register import ensure_pending_license
            ensure_pending_license(shop=site, owner_email=owner_login,
                                   shop_name=shop_name)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "shop license create")

        # Warm the fresh site so the owner's FIRST open isn't a cold start (the
        # web workers were just restarted above). Runs AFTER 'ready' is written,
        # so it never delays the status the app polls. Best-effort.
        try:
            import requests as _rq
            for _ in range(2):
                try:
                    _rq.get(url + "/api/method/ping", timeout=12, verify=False)
                except Exception:
                    pass
        except Exception:
            pass
        # Email the owner a welcome + login details (best-effort; a mail
        # failure must never break a shop that is already provisioned).
        try:
            if email and email.strip():
                _send_welcome_email(email.strip(), shop_name, url,
                                    owner_login, password)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "welcome email")
    except subprocess.TimeoutExpired:
        from aidots_hospitality.tenant.api import write_status
        write_status(token, status="failed",
                     message="Timed out while creating the shop")
    except Exception as e:
        from aidots_hospitality.tenant.api import write_status
        write_status(token, status="failed",
                     message="Provisioning error", error=str(e))


def clean_shop_data():
    """Runs ON a shop site: wipe all template data (items, categories,
    adjustments, transactions) so the shop is truly empty. Idempotent."""
    import frappe
    for dt in ("Sales Invoice Item", "Sales Invoice", "POS Invoice Item",
               "POS Invoice", "Stock Reconciliation Item", "Stock Reconciliation",
               "Stock Ledger Entry", "GL Entry", "Payment Entry",
               "Item Price", "Bin", "Item Default", "Item Reorder",
               "Item Barcode", "Item", "Brand"):
        try:
            frappe.db.sql("DELETE FROM `tab{0}`".format(dt))
        except Exception:
            pass
    # Clear customers/suppliers but keep the default Walk-In Customer.
    try:
        frappe.db.sql("DELETE FROM `tabCustomer` WHERE name != 'Walk-In Customer'")
        frappe.db.sql("DELETE FROM `tabSupplier`")
    except Exception:
        pass
    try:
        frappe.db.sql("DELETE FROM `tabPOS Profile Item Group`")
    except Exception:
        pass
    try:
        frappe.db.sql("DELETE FROM `tabItem Group` WHERE name != 'All Item Groups'")
        frappe.db.sql("UPDATE `tabItem Group` SET lft=1, rgt=2, is_group=1, "
                      "parent_item_group='' WHERE name='All Item Groups'")
    except Exception:
        pass
    frappe.db.commit()
    print("SHOP_CLEANED")


def _primary_company():
    """The company that actually owns this shop's data — the one linked to the
    POS Profile (falling back to whoever owns the most warehouses)."""
    import frappe
    prof = frappe.get_all("POS Profile", fields=["company"], limit=1)
    if prof and prof[0].get("company"):
        return prof[0]["company"]
    rows = frappe.db.sql(
        "SELECT company FROM `tabWarehouse` WHERE ifnull(company,'')!='' "
        "GROUP BY company ORDER BY COUNT(*) DESC LIMIT 1", as_dict=True)
    if rows:
        return rows[0]["company"]
    comps = frappe.get_all("Company", pluck="name")
    return comps[0] if comps else None


def _catalog_from_custom(custom):
    """Build a catalog dict from the app-supplied item list."""
    from frappe.utils import flt
    cats, brands, items = [], [], []
    for it in (custom or []):
        name = (it.get("name") or "").strip()
        if not name:
            continue
        cat = (it.get("category") or "").strip()
        brand = (it.get("brand") or "").strip()
        if cat and cat not in cats:
            cats.append(cat)
        if brand and brand not in brands:
            brands.append(brand)
        items.append((name, cat or "All Item Groups", brand or None,
                      flt(it.get("rate")), flt(it.get("stock")),
                      (it.get("code") or "").strip(),
                      ((it.get("sku") or it.get("barcode")) or "").strip(),
                      (it.get("unit") or "").strip(),
                      flt(it.get("pieces_per_box")),
                      flt(it.get("cost")),
                      flt(it.get("gst")),
                      (it.get("hsn") or "").strip()))
    return {"categories": cats, "brands": brands, "items": items}


def _seed_starter_data(business_type):
    from aidots_hospitality.tenant.starter_data import get_starter_data_any
    data = get_starter_data_any(business_type) or {}
    # New shops start with zero stock; the owner sets quantities manually.
    if data.get("items"):
        data = dict(data)
        data["items"] = [(n, c, b, r, 0) for (n, c, b, r, s) in data["items"]]
    _seed_from(data)


def _seed_from(data):
    """Seed categories, brands, items (+price, +opening stock)."""
    import frappe
    if not data or not data.get("items"):
        return

    for cat in data.get("categories", []):
        if cat and not frappe.db.exists("Item Group", cat):
            try:
                frappe.get_doc({
                    "doctype": "Item Group",
                    "item_group_name": cat,
                    "parent_item_group": "All Item Groups",
                    "is_group": 0,
                }).insert(ignore_permissions=True)
            except Exception:
                pass

    for br in data.get("brands", []):
        if br and not frappe.db.exists("Brand", br):
            try:
                frappe.get_doc({"doctype": "Brand", "brand": br}).insert(
                    ignore_permissions=True)
            except Exception:
                pass

    company = _primary_company()
    warehouse = frappe.db.get_value("Warehouse", "Stores - Electrical", "name") \
        or frappe.db.get_value(
            "Warehouse", {"company": company, "is_group": 0}, "name")
    price_list = frappe.db.get_value(
        "Price List", {"selling": 1}, "name") or "Standard Selling"

    opening = []
    has_pos_code = frappe.db.has_column("Item", "custom_pos_code")
    has_unit = frappe.db.has_column("Item", "custom_unit_size")
    if not has_unit:
        try:
            from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
            create_custom_fields({"Item": [{"fieldname": "custom_unit_size", "label": "Unit / Pack Size", "fieldtype": "Data", "insert_after": "stock_uom"}]}, ignore_validate=True)
            has_unit = frappe.db.has_column("Item", "custom_unit_size")
        except Exception:
            has_unit = False
    has_ppb = frappe.db.has_column("Item", "custom_pieces_per_box")
    if not has_ppb:
        try:
            from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
            create_custom_fields({"Item": [{"fieldname": "custom_pieces_per_box", "label": "Pieces per Box", "fieldtype": "Float", "insert_after": "custom_unit_size"}]}, ignore_validate=True)
            has_ppb = frappe.db.has_column("Item", "custom_pieces_per_box")
        except Exception:
            has_ppb = False
    has_gst = frappe.db.has_column("Item", "custom_gst_rate")
    if not has_gst:
        try:
            from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
            create_custom_fields({"Item": [{"fieldname": "custom_gst_rate", "label": "GST Rate", "fieldtype": "Float", "insert_after": "custom_pieces_per_box"}]}, ignore_validate=True)
            has_gst = frappe.db.has_column("Item", "custom_gst_rate")
        except Exception:
            has_gst = False
    has_hsn = frappe.db.has_column("Item", "custom_hsn_code")
    if not has_hsn:
        try:
            from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
            create_custom_fields({"Item": [{"fieldname": "custom_hsn_code", "label": "HSN Code", "fieldtype": "Data", "insert_after": "custom_gst_rate"}]}, ignore_validate=True)
            has_hsn = frappe.db.has_column("Item", "custom_hsn_code")
        except Exception:
            has_hsn = False
    for row in data.get("items", []):
        name, cat, brand, rate, stock = row[0], row[1], row[2], row[3], row[4]
        code = (row[5] if len(row) > 5 else "") or ""
        sku = (row[6] if len(row) > 6 else "") or ""
        unit = (row[7] if len(row) > 7 else "") or ""
        ppb = (row[8] if len(row) > 8 else 0) or 0
        cost = (row[9] if len(row) > 9 else 0) or 0
        gst = (row[10] if len(row) > 10 else 0) or 0
        hsn = (row[11] if len(row) > 11 else "") or ""
        if frappe.db.exists("Item", name):
            continue
        doc = {
            "doctype": "Item",
            "item_code": name,
            "item_name": name,
            "item_group": cat if frappe.db.exists("Item Group", cat)
            else "All Item Groups",
            "stock_uom": "Nos",
            "is_stock_item": 1,
            "standard_rate": rate,
        }
        if brand:
            doc["brand"] = brand
        if code and has_pos_code:
            doc["custom_pos_code"] = code
        # Supplier Material code -> Item Barcode (for scanning / reorder).
        if sku:
            doc["barcodes"] = [{"barcode": sku}]
        if unit and has_unit:
            doc["custom_unit_size"] = unit
        if ppb and has_ppb:
            doc["custom_pieces_per_box"] = ppb
        if cost:
            doc["valuation_rate"] = cost
        if gst and has_gst:
            doc["custom_gst_rate"] = gst
        if hsn and has_hsn:
            doc["custom_hsn_code"] = hsn
        try:
            frappe.get_doc(doc).insert(ignore_permissions=True)
        except Exception:
            continue
        if rate:
            try:
                frappe.get_doc({
                    "doctype": "Item Price",
                    "item_code": name,
                    "price_list": price_list,
                    "price_list_rate": rate,
                }).insert(ignore_permissions=True)
            except Exception:
                pass
        if stock and warehouse:
            opening.append({
                "item_code": name, "warehouse": warehouse,
                "qty": stock, "valuation_rate": cost or rate or 1,
            })
    frappe.db.commit()

    if opening and warehouse:
        try:
            opening_acct = frappe.db.get_value(
                "Account",
                {"company": company, "account_name": "Temporary Opening",
                 "is_group": 0},
                "name",
            )
            sr = frappe.get_doc({
                "doctype": "Stock Reconciliation",
                "purpose": "Opening Stock",
                "company": company,
                "expense_account": opening_acct,
                "items": opening,
            })
            sr.insert(ignore_permissions=True)
            sr.submit()
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()


def setup_new_shop(cfg):
    """Runs ON the new site: brand it for this shop and clear template data."""
    import frappe
    d = json.loads(cfg)

    # India shops: set the site timezone up front so order/KOT/payment
    # timestamps match the device. The platform default is Europe/London, which
    # skewed the "X ago" display by ~4.5h for IST users. Idempotent.
    try:
        _ss = frappe.get_single("System Settings")
        if (_ss.time_zone or "") != "Asia/Kolkata":
            _ss.time_zone = "Asia/Kolkata"
            _ss.save(ignore_permissions=True)
            frappe.db.commit()
    except Exception:
        pass

    # Grant the shop manager role permission to CREATE suppliers. ERPNext only
    # gives Stock Manager READ on Supplier by default, so adding a supplier from
    # the Purchase screen used to 403. Idempotent.
    try:
        from frappe.permissions import add_permission, update_permission_property
        add_permission("Supplier", "Stock Manager", 0)
        for _sp in ("read", "write", "create", "delete"):
            update_permission_property("Supplier", "Stock Manager", 0, _sp, "1")
        frappe.db.commit()
    except Exception:
        pass

    # The app fetches the per-item Expiry Date (`custom_expiry_date`) with every
    # inventory load, so a site missing this custom field would fail the whole
    # Item fetch ("invalid field") and show zero items. Create it up front on
    # every new shop so inventory never breaks.
    try:
        if not frappe.db.exists("Custom Field",
                                {"dt": "Item", "fieldname": "custom_expiry_date"}):
            ins = "end_of_life" if frappe.db.exists(
                "DocField", {"parent": "Item", "fieldname": "end_of_life"}) \
                else "shelf_life_in_days"
            frappe.get_doc({
                "doctype": "Custom Field", "dt": "Item",
                "fieldname": "custom_expiry_date", "label": "Expiry Date",
                "fieldtype": "Date", "insert_after": ins,
            }).insert(ignore_permissions=True)
            frappe.db.commit()
    except Exception:
        pass

    # Provision GST (India): custom fields for GST%/HSN, an Output GST
    # account, and Item Tax Templates for each slab, so per-item GST works
    # out of the box on a brand-new shop.
    try:
        from aidots_hospitality.retail_operations.api.gst import ensure_gst_setup
        ensure_gst_setup()
    except Exception:
        pass

    # Store the shop profile in a single, easy-to-read place: Global Defaults +
    # a JSON we expose via get_shop_profile(). Kept simple + robust.
    profile = {
        "shop_name": d.get("shop_name"),
        "business_name": d.get("business_name"),
        "phone": d.get("phone"),
        "address": d.get("address"),
        "email": d.get("email"),
        "gst": d.get("gst"),
    }
    # Persist as a System Settings note-style single via frappe.db (Website Settings)
    try:
        ws = frappe.get_single("Website Settings")
        ws.db_set("app_name", d.get("shop_name") or ws.app_name, commit=False)
    except Exception:
        pass

    # Rebrand the POS App Config (this is what the app shows as the business
    # name / "Business Configuration") so it reads the shop's name, not Dhiraj.
    brand = d.get("business_name") or d.get("shop_name") or ""
    try:
        for c in frappe.get_all("POS App Config", pluck="name"):
            doc = frappe.get_doc("POS App Config", c)
            for f in ("business_name", "restaurant_name", "shop_name",
                      "company_name"):
                if doc.meta.has_field(f):
                    doc.set(f, brand)
            if d.get("phone") and doc.meta.has_field("phone"):
                doc.phone = d["phone"]
            if d.get("address") and doc.meta.has_field("address"):
                doc.address = d["address"]
            if d.get("gst"):
                for gf in ("gstin", "gst_number", "tax_id"):
                    if doc.meta.has_field(gf):
                        doc.set(gf, d["gst"])
            doc.save(ignore_permissions=True)
    except Exception:
        frappe.db.rollback()

    # Rename the cloned POS Profile ("Dhiraj POS") to this shop's name.
    try:
        profiles = frappe.get_all("POS Profile", pluck="name")
        new_pos = (d.get("shop_name") or "Shop").strip() + " POS"
        if profiles and profiles[0] != new_pos \
                and not frappe.db.exists("POS Profile", new_pos):
            frappe.rename_doc("POS Profile", profiles[0], new_pos, force=True)
    except Exception:
        frappe.db.rollback()

    # Save the profile JSON on a Frappe "Prepared Report"-free simple store:
    # write to a site-local file the shop-profile API reads.
    site_path = frappe.utils.get_site_path()
    with open(os.path.join(site_path, "shop_profile.json"), "w") as f:
        json.dump(profile, f)

    # Point the shop's DEFAULT company at the one that actually owns the
    # warehouses / accounts / POS Profile. We deliberately DO NOT rename the
    # ERPNext Company: renaming rewrites warehouse + account names and breaks
    # stock adjustments ("Warehouse X does not belong to company Y"). The
    # shop's display name is already handled by the POS App Config rebranding
    # above, so the ERPNext Company name can stay as-is internally.
    try:
        # Anchor on the company that actually owns the "Stores - Electrical"
        # warehouse (the real data company) rather than any renamed/duplicate
        # one. Fall back to the POS Profile's company if the warehouse is gone.
        keep = frappe.db.sql(
            "SELECT company FROM `tabWarehouse` WHERE name='Stores - Electrical' "
            "LIMIT 1")
        keep = keep[0][0] if keep else _primary_company()
        if keep:
            # Point default + user-default + POS Profile at the keep company.
            frappe.db.sql(
                "UPDATE `tabSingles` SET value=%s WHERE doctype='Global Defaults'"
                " AND field='default_company'", keep)
            frappe.db.sql(
                "UPDATE `tabDefaultValue` SET defvalue=%s WHERE defkey='company'",
                keep)
            frappe.db.sql("UPDATE `tabPOS Profile` SET company=%s", keep)
            # Delete every OTHER company and everything scoped to it, so no
            # stray warehouse/account can ever mismatch the shop's company.
            frappe.db.sql(
                "DELETE FROM `tabBin` WHERE warehouse IN "
                "(SELECT name FROM `tabWarehouse` WHERE company<>%s)", keep)
            for t in ("Warehouse", "Account", "Cost Center", "Item Default"):
                frappe.db.sql(
                    "DELETE FROM `tab{0}` WHERE ifnull(company,'')<>'' "
                    "AND company<>%s".format(t), keep)
            frappe.db.sql("DELETE FROM `tabCompany` WHERE name<>%s", keep)
            if d.get("gst"):
                frappe.db.sql("UPDATE `tabCompany` SET tax_id=%s WHERE name=%s",
                              (d["gst"], keep))
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

    # Localise the kept company to an Indian shop: India / INR (accounts too),
    # renamed to this shop's name. The template is internally a UK/GBP company;
    # each shop is its own site so this is safe. set_value bypasses the
    # currency-change guard (the clone's transactions are wiped anyway).
    try:
        keep = _primary_company()
        if keep:
            frappe.db.set_value("Company", keep, "default_currency", "INR")
            frappe.db.set_value("Company", keep, "country", "India")
            frappe.db.sql(
                "UPDATE `tabAccount` SET account_currency='INR' WHERE company=%s"
                " AND ifnull(account_currency,'') NOT IN ('', 'INR')", keep)
            frappe.db.sql("UPDATE `tabPOS Profile` SET currency='INR'")
            frappe.db.commit()
            new_name = (d.get("business_name") or d.get("shop_name")
                        or "").strip()
            if new_name and new_name != keep \
                    and not frappe.db.exists("Company", new_name):
                frappe.rename_doc("Company", keep, new_name, force=True)
                frappe.db.commit()
    except Exception:
        frappe.db.rollback()

    # Keep ONLY this shop's POS profile; drop the template's leftovers
    # ("Retail POS", "The Crown POS", etc.).
    try:
        shop_pos = (d.get("shop_name") or "Shop").strip() + " POS"
        for p in frappe.get_all("POS Profile", pluck="name"):
            if p != shop_pos:
                try:
                    frappe.delete_doc("POS Profile", p, force=True,
                                      ignore_permissions=True)
                except Exception:
                    pass
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

    # Wipe the template's data so the new shop starts EMPTY — transactions,
    # products, stock adjustments AND categories. Raw SQL bypasses link
    # validation so it clears cleanly.
    for dt in ("Sales Invoice Item", "Sales Invoice", "POS Invoice Item",
               "POS Invoice", "Stock Reconciliation Item", "Stock Reconciliation",
               "Stock Ledger Entry", "GL Entry", "Payment Entry",
               "Item Price", "Bin", "Item Default", "Item Reorder",
               "Item Barcode", "Item", "Brand"):
        try:
            frappe.db.sql("DELETE FROM `tab{0}`".format(dt))
        except Exception:
            pass
    # Clear customers/suppliers but keep the default Walk-In Customer.
    try:
        frappe.db.sql("DELETE FROM `tabCustomer` WHERE name != 'Walk-In Customer'")
        frappe.db.sql("DELETE FROM `tabSupplier`")
    except Exception:
        pass

    # Clear the template's categories — keep only the mandatory root group so
    # the new shop starts with a blank category list.
    try:
        frappe.db.sql("DELETE FROM `tabPOS Profile Item Group`")
    except Exception:
        pass
    try:
        frappe.db.sql(
            "DELETE FROM `tabItem Group` WHERE name != 'All Item Groups'")
        frappe.db.sql(
            "UPDATE `tabItem Group` SET lft=1, rgt=2, is_group=1, "
            "parent_item_group='' WHERE name='All Item Groups'")
    except Exception:
        pass
    frappe.db.commit()

    # Seed a starter catalog matched to the chosen business type so the
    # shop opens with relevant items, categories, brands and stock.
    try:
        custom = d.get("custom_items")
        if custom:
            _seed_from(_catalog_from_custom(custom))
        else:
            _seed_starter_data(d.get("business_type"))
    except Exception:
        frappe.db.rollback()

    # Declutter the Desk sidebar: show only the shop-relevant
    # workspaces (see hide_desk_clutter). Cosmetic + reversible.
    try:
        hide_desk_clutter()
    except Exception:
        pass
    # Install the clean POS Sales Register report for this shop.
    try:
        ensure_pos_sales_register()
    except Exception:
        pass
    try:
        ensure_pos_item_sales()
    except Exception:
        pass
    # Create the POS Staff Role registry + seed distinct per-role defaults so
    # this new shop's roles don't all fall back to the permissive default.
    try:
        from aidots_hospitality.retail_operations.api.staff_perms import ensure_staff_roles
        ensure_staff_roles(d.get("business_type"))
    except Exception:
        frappe.log_error(frappe.get_traceback(), "ensure_staff_roles failed")

    # RESTAURANT shop: turn the seeded dishes into a Restaurant Menu + Courses +
    # a Restaurant + Tables, and point the POS Profile at it. Each restaurant is
    # its OWN site, so the whole site IS this one restaurant.
    try:
        from aidots_hospitality.tenant.starter_data import is_restaurant_type
        if is_restaurant_type(d.get("business_type")):
            _setup_restaurant_on_site(d)
    except Exception:
        frappe.log_error(frappe.get_traceback(),
                         "restaurant site setup failed")



def hide_desk_clutter():
    """Declutter the Frappe Desk sidebar for a POS shop: keep only the few
    workspaces a shop owner needs and hide the rest (Manufacturing, Assets,
    Quality, Projects, CRM, Website, Support, etc.).

    This ONLY toggles Workspace.is_hidden -- no data, reports, doctypes or the
    Flutter app are affected, and it is fully reversible (set is_hidden=0)."""
    import frappe
    KEEP = {"Home", "AIDOTS Hospitality", "Selling", "Stock", "Buying",
            "Accounting", "Users"}
    try:
        for ws in frappe.get_all("Workspace", filters={"public": 1}, pluck="name"):
            hidden = 0 if ws in KEEP else 1
            if frappe.db.get_value("Workspace", ws, "is_hidden") != hidden:
                frappe.db.set_value("Workspace", ws, "is_hidden", hidden,
                                    update_modified=False)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


def ensure_pos_sales_register():
    """Create/refresh a clean 'POS Sales Register' Query Report for the shop.

    ERPNext's stock Sales Register has ~25 columns (Project, Cost Center, Tax
    Id, Delivery Note...) that are empty and clutter a shop's PDF. This keeps
    only what a shopkeeper reads: date, invoice, type, customer, totals, paid,
    outstanding and payment mode. Idempotent + fully removable.

    - Filters carry DEFAULT dates (month start -> today) via the report JS, so
      it opens without a 'from_date' KeyError and shows this month straight away.
    - add_total_row=1 => an automatic Total row (Grand Total / Paid / Outstanding).
    - Compact column widths (~920px) so the PDF fits an A4 landscape with room."""
    import frappe

    NAME = "POS Sales Register"
    query = r"""
        SELECT
          si.posting_date AS "Date:Date:80",
          si.name AS "Invoice:Link/Sales Invoice:130",
          CASE WHEN si.is_return = 1 THEN 'Return' ELSE 'Sale' END AS "Type:Data:60",
          si.customer AS "Customer:Link/Customer:150",
          si.net_total AS "Items Total:Currency:95",
          si.total_taxes_and_charges AS "Tax:Currency:75",
          si.grand_total AS "Grand Total:Currency:105",
          (si.grand_total - si.outstanding_amount) AS "Paid:Currency:90",
          si.outstanding_amount AS "Outstanding:Currency:100",
          COALESCE(
            (SELECT GROUP_CONCAT(DISTINCT sip.mode_of_payment SEPARATOR ', ')
             FROM `tabSales Invoice Payment` sip WHERE sip.parent = si.name),
            CASE
              WHEN si.is_return = 1 THEN 'Refund'
              WHEN si.outstanding_amount > 0 THEN 'Udhaar'
              ELSE 'Paid'
            END
          ) AS "Payment:Data:90"
        FROM `tabSales Invoice` si
        WHERE si.docstatus = 1
          AND si.posting_date BETWEEN %(from_date)s AND %(to_date)s
        ORDER BY si.posting_date DESC, si.creation DESC
    """
    js = (
        'frappe.query_reports["POS Sales Register"] = {\n'
        '    "filters": [\n'
        '        {"fieldname": "from_date", "label": "From Date", "fieldtype": "Date",'
        ' "reqd": 1, "default": frappe.datetime.month_start()},\n'
        '        {"fieldname": "to_date", "label": "To Date", "fieldtype": "Date",'
        ' "reqd": 1, "default": frappe.datetime.get_today()}\n'
        '    ]\n'
        '};\n'
    )
    filters = [
        {"fieldname": "from_date", "label": "From Date", "fieldtype": "Date"},
        {"fieldname": "to_date", "label": "To Date", "fieldtype": "Date"},
    ]
    try:
        if frappe.db.exists("Report", NAME):
            doc = frappe.get_doc("Report", NAME)
        else:
            doc = frappe.new_doc("Report")
            doc.report_name = NAME
        doc.report_type = "Query Report"
        doc.ref_doctype = "Sales Invoice"
        doc.is_standard = "No"
        doc.module = "Accounts"
        doc.query = query
        doc.javascript = js
        doc.add_total_row = 1
        doc.disabled = 0
        doc.set("filters", [])
        for f in filters:
            doc.append("filters", f)
        doc.save(ignore_permissions=True)
        frappe.db.commit()
        return {"ok": True, "report": NAME}
    except Exception:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "ensure_pos_sales_register failed")
        return {"ok": False}


def ensure_pos_item_sales():
    """Create/refresh a clean 'POS Item Sales' Query Report (item-wise).

    ERPNext's 'Item-wise Sales Register' has ~26 columns (Territory, Project,
    Company, Sales Order, Cost Center...) that clutter a shop's PDF. This keeps
    only what a shopkeeper reads per line: date, invoice, item, category, qty,
    rate, amount and customer. Idempotent + fully removable."""
    import frappe

    NAME = "POS Item Sales"
    query = r"""
        SELECT
          si.posting_date AS "Date:Date:85",
          si.name AS "Invoice:Link/Sales Invoice:130",
          sii.item_name AS "Item:Data:170",
          COALESCE(it.item_group, '') AS "Category:Data:120",
          sii.qty AS "Qty:Float:70",
          sii.rate AS "Rate:Currency:90",
          sii.amount AS "Amount:Currency:110",
          si.customer AS "Customer:Link/Customer:150"
        FROM `tabSales Invoice Item` sii
        INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
        LEFT JOIN `tabItem` it ON it.name = sii.item_code
        WHERE si.docstatus = 1
          AND si.is_return = 0
          AND si.posting_date BETWEEN %(from_date)s AND %(to_date)s
        ORDER BY si.posting_date DESC, si.name DESC
    """
    js = (
        'frappe.query_reports["POS Item Sales"] = {\n'
        '    "filters": [\n'
        '        {"fieldname": "from_date", "label": "From Date", "fieldtype": "Date",'
        ' "reqd": 1, "default": frappe.datetime.month_start()},\n'
        '        {"fieldname": "to_date", "label": "To Date", "fieldtype": "Date",'
        ' "reqd": 1, "default": frappe.datetime.get_today()}\n'
        '    ]\n'
        '};\n'
    )
    filters = [
        {"fieldname": "from_date", "label": "From Date", "fieldtype": "Date"},
        {"fieldname": "to_date", "label": "To Date", "fieldtype": "Date"},
    ]
    try:
        if frappe.db.exists("Report", NAME):
            doc = frappe.get_doc("Report", NAME)
        else:
            doc = frappe.new_doc("Report")
            doc.report_name = NAME
        doc.report_type = "Query Report"
        doc.ref_doctype = "Sales Invoice"
        doc.is_standard = "No"
        doc.module = "Accounts"
        doc.query = query
        doc.javascript = js
        doc.add_total_row = 1
        doc.disabled = 0
        doc.set("filters", [])
        for f in filters:
            doc.append("filters", f)
        doc.save(ignore_permissions=True)
        frappe.db.commit()
        return {"ok": True, "report": NAME}
    except Exception:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "ensure_pos_item_sales failed")
        return {"ok": False}


def _ensure_owner_user(email, password, full_name=None):
    """Create/refresh the shop owner's login User from the registration email,
    so the owner signs in with THEIR email instead of the generic
    'Administrator'. System Manager role gives full owner access; the built-in
    Administrator stays untouched as a backup super-admin. Idempotent."""
    import frappe
    email = (email or "").strip().lower()
    password = password or ""
    if not email or "@" not in email or not password:
        return {"ok": False, "reason": "no valid email/password"}
    try:
        if frappe.db.exists("User", email):
            u = frappe.get_doc("User", email)
        else:
            u = frappe.new_doc("User")
            u.email = email
            u.first_name = (full_name or "Shop Owner").strip() or "Shop Owner"
        u.user_type = "System User"
        u.enabled = 1
        u.send_welcome_email = 0
        have = {r.role for r in u.get("roles", [])}
        for role in ("System Manager", "Accounts Manager", "Sales Manager",
                     "Stock Manager", "Item Manager"):
            if role not in have and frappe.db.exists("Role", role):
                u.append("roles", {"role": role})
        u.flags.ignore_permissions = True
        u.save(ignore_permissions=True)
        # Set the password directly so Frappe's password-strength policy
        # can't reject the simple password a shopkeeper chose (same as the
        # site's set-admin-password, which also bypasses the policy).
        from frappe.utils.password import update_password
        update_password(email, password)
        frappe.db.commit()
        return {"ok": True, "user": email}
    except Exception:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "_ensure_owner_user failed")
        return {"ok": False}


def _ensure_restaurant_custom_fields():
    """Create every custom field a restaurant shop needs UP FRONT, so a brand-
    new shop is complete from birth instead of relying on each feature's lazy
    _ensure_* to fire on first use. Historically the first order on a fresh shop
    crashed because sync_order read User.custom_pos_role before anything created
    it. Best-effort + idempotent: a failure in one never blocks the others."""
    import importlib
    import frappe
    _ensurers = (
        ("aidots_hospitality.retail_operations.api.staff_users", "_ensure_custom_field"),
        ("aidots_hospitality.restaurant_operations.api.table", "_ensure_table_label_field"),
        ("aidots_hospitality.restaurant_operations.api.recipe", "_ensure_field"),
        ("aidots_hospitality.restaurant_operations.api.kitchens", "_ensure_user_kitchen_field"),
        ("aidots_hospitality.restaurant_operations.api.menu", "_ensure_food_fields"),
        ("aidots_hospitality.restaurant_operations.api.menu", "_ensure_soldout_field"),
        ("aidots_hospitality.web_ordering", "_ensure_web_fields"),
        ("aidots_hospitality.web_ordering", "_ensure_brand_fields"),
        ("aidots_hospitality.web_ordering", "_ensure_weborder_invoice_fields"),
        ("aidots_hospitality.retail_operations.api.khata", "_ensure_khata_branch_fields"),
    )
    for mod, fn in _ensurers:
        try:
            getattr(importlib.import_module(mod), fn)()
        except Exception:
            frappe.log_error(frappe.get_traceback(), "ensure field failed: {0}.{1}".format(mod, fn))
    try:
        frappe.db.commit()
    except Exception:
        pass


def _setup_restaurant_on_site(d):
    """On a fresh (retail-base) shop site, create the restaurant structure from
    the seeded catalog: Menu Courses + Restaurant Menu + Restaurant + a room +
    tables, and set the POS Profile's custom_restaurant. Item codes == item
    names on this site (see _seed_from)."""
    import frappe

    _ensure_restaurant_custom_fields()

    company = _primary_company()
    shop_name = (d.get("shop_name") or d.get("business_name")
                 or company or "Restaurant").strip()

    branch = frappe.db.get_value("Branch", {}, "name")
    if not branch:
        branch = frappe.get_doc({"doctype": "Branch",
                                 "branch": "Main"}).insert(
            ignore_permissions=True).name

    # Build the menu from the items ACTUALLY seeded on this site (each item's
    # Item Group is its course), so a customised catalog still maps 1:1.
    menu_rows = []
    for it in frappe.get_all("Item", filters={"disabled": 0},
                             fields=["name", "item_name", "item_group",
                                     "standard_rate"]):
        course = (it.get("item_group") or "").strip()
        if course in ("", "All Item Groups", "Products", "Services"):
            course = "Menu"
        if not frappe.db.exists("Menu Course", course):
            try:
                frappe.get_doc({"doctype": "Menu Course",
                                "course": course}).insert(
                    ignore_permissions=True)
            except Exception:
                pass
        menu_rows.append({
            "item": it["name"], "item_name": it.get("item_name") or it["name"],
            "rate": it.get("standard_rate") or 0, "course": course,
        })
    if not menu_rows:
        return

    menu_name = "{0} Menu".format(shop_name)[:140]
    if not frappe.db.exists("Restaurant Menu", menu_name):
        frappe.get_doc({
            "doctype": "Restaurant Menu", "name": menu_name,
            "menu_name": menu_name, "branch": branch, "items": menu_rows,
        }).insert(ignore_permissions=True)

    rest_name = shop_name[:140]
    if not frappe.db.exists("Restaurant", rest_name):
        prefix = "".join(w[0] for w in shop_name.split()[:3]).upper() or "RST"
        frappe.get_doc({
            "doctype": "Restaurant", "name": rest_name,
            "restaurant_name": shop_name, "company": company, "branch": branch,
            "invoice_series_prefix": prefix + "-", "active_menu": menu_name,
        }).insert(ignore_permissions=True)

    room = "Main Hall"
    if not frappe.db.exists("Restaurant Room", room):
        try:
            frappe.get_doc({"doctype": "Restaurant Room", "name": room,
                            "room_name": room, "branch": branch,
                            "restaurant": rest_name}).insert(
                ignore_permissions=True)
        except Exception:
            frappe.get_doc({"doctype": "Restaurant Room", "name": room,
                            "branch": branch}).insert(ignore_permissions=True)
    try:
        _ntables = int(d.get("tables") or 1)
    except Exception:
        _ntables = 1
    _ntables = max(1, min(_ntables, 200))
    for i in range(1, _ntables + 1):
        tname = "T-{0}".format(i)
        if not frappe.db.exists("Restaurant Table", tname):
            try:
                frappe.get_doc({
                    "doctype": "Restaurant Table", "name": tname,
                    "restaurant": rest_name, "restaurant_room": room,
                    "no_of_seats": 4, "status": "Available",
                }).insert(ignore_permissions=True)
            except Exception:
                pass

    # Order Types + a Production Unit (kitchen station) — WITHOUT these the
    # order -> KOT -> Kitchen Display flow can't run, so seed sensible defaults.
    for ot in ("Dine In", "Takeaway", "Delivery"):
        if not frappe.db.exists("Order Type", ot):
            try:
                frappe.get_doc({"doctype": "Order Type",
                                "order_type_name": ot}).insert(
                    ignore_permissions=True)
            except Exception:
                pass
    if frappe.db.exists("DocType", "Production Unit"):
        pu = "Main Kitchen"
        if not frappe.db.exists("Production Unit", pu):
            try:
                frappe.get_doc({
                    "doctype": "Production Unit", "production_name": pu,
                    "restaurant": rest_name,
                }).insert(ignore_permissions=True)
            except Exception:
                pass
    try:
        if frappe.db.exists("Order Type", "Dine In"):
            frappe.db.set_value("Restaurant", rest_name,
                                "default_order_type", "Dine In")
    except Exception:
        pass

    # point every POS Profile on this (single-restaurant) site at the restaurant
    # and ensure it offers Cash + UPI + Card (new shops used to get Cash only).
    for p in frappe.get_all("POS Profile", pluck="name"):
        try:
            frappe.db.set_value("POS Profile", p, "custom_restaurant", rest_name)
        except Exception:
            pass
        try:
            _pp = frappe.get_doc("POS Profile", p)
            _have = {r.mode_of_payment for r in _pp.payments}
            _added = False
            for _mode in ("Cash", "UPI", "Card"):
                if _mode not in _have and frappe.db.exists("Mode of Payment", _mode):
                    _pp.append("payments", {"mode_of_payment": _mode,
                                            "default": 1 if _mode == "Cash" else 0})
                    _added = True
            if _added:
                _pp.save(ignore_permissions=True)
        except Exception:
            pass

    # An OPEN POS Opening Entry is REQUIRED before the restaurant order flow can
    # save its POS Invoice (else: "No open POS Opening Entry found"). Open one so
    # orders -> KOT -> Kitchen work out of the box.
    try:
        pp = frappe.db.get_value("POS Profile", {}, "name")
        if pp and not frappe.db.get_value(
                "POS Opening Entry",
                {"pos_profile": pp, "status": "Open", "docstatus": 1}, "name"):
            puser = frappe.db.get_value("POS Profile User", {"parent": pp},
                                        "user") or "Administrator"
            ope = frappe.get_doc({
                "doctype": "POS Opening Entry",
                "company": frappe.db.get_value("POS Profile", pp, "company"),
                "pos_profile": pp, "user": puser,
                "period_start_date": frappe.utils.now(),
                "posting_date": frappe.utils.today(),
                "balance_details": [
                    {"mode_of_payment": "Cash", "opening_amount": 0}],
            })
            ope.insert(ignore_permissions=True)
            ope.submit()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "POS opening entry failed")

    frappe.db.commit()


def localise_shop():
    """One-off fix for an EXISTING cloned shop site (does NOT wipe items):
    make its company India / INR (accounts too), rename the company to the
    shop's name (read from POS App Config business_name), and drop leftover
    template POS profiles. Run ON the shop's own site via bench execute."""
    import frappe
    biz = None
    for c in frappe.get_all("POS App Config", pluck="name"):
        biz = frappe.db.get_value("POS App Config", c, "business_name")
        if biz:
            break
    biz = (biz or "").strip()
    keep = _primary_company()
    if not keep:
        return "no company found"
    frappe.db.set_value("Company", keep, "default_currency", "INR")
    frappe.db.set_value("Company", keep, "country", "India")
    frappe.db.sql(
        "UPDATE `tabAccount` SET account_currency='INR' WHERE company=%s"
        " AND ifnull(account_currency,'') NOT IN ('', 'INR')", keep)
    frappe.db.sql("UPDATE `tabPOS Profile` SET currency='INR'")
    frappe.db.commit()
    if biz and biz != keep and not frappe.db.exists("Company", biz):
        frappe.rename_doc("Company", keep, biz, force=True)
        keep = biz
        frappe.db.commit()
    shop_pos = biz + " POS"
    kept_profiles = []
    for p in frappe.get_all("POS Profile", pluck="name"):
        if p == shop_pos:
            kept_profiles.append(p)
            continue
        try:
            frappe.delete_doc("POS Profile", p, force=True,
                              ignore_permissions=True)
        except Exception:
            kept_profiles.append(p + "(kept:err)")
    frappe.db.commit()
    return "localised company='{0}' INR/India; profiles={1}".format(
        keep, kept_profiles)


def make_clean_base():
    """ONE-TIME: turn the cloned site into a CLEAN India/INR RETAIL base with
    NO restaurant data and the restaurant workspace hidden. Run once on the
    base site; every shop is then cloned from it."""
    import frappe
    keep = _primary_company()
    base_name = "EasyPOS Retail Base"
    if keep:
        frappe.db.set_value("Company", keep, "default_currency", "INR")
        frappe.db.set_value("Company", keep, "country", "India")
        frappe.db.sql(
            "UPDATE `tabAccount` SET account_currency='INR' WHERE company=%s"
            " AND ifnull(account_currency,'') NOT IN ('','INR')", keep)
        frappe.db.commit()
        if keep != base_name and not frappe.db.exists("Company", base_name):
            try:
                frappe.rename_doc("Company", keep, base_name, force=True)
                keep = base_name
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
    # wipe items / transactions / customers / categories
    for dt in ("Sales Invoice Item", "Sales Invoice", "POS Invoice Item",
               "POS Invoice", "Stock Reconciliation Item",
               "Stock Reconciliation", "Stock Ledger Entry", "GL Entry",
               "Payment Entry", "Item Price", "Bin", "Item Default",
               "Item Reorder", "Item Barcode", "Item", "Brand"):
        try:
            frappe.db.sql("DELETE FROM `tab{0}`".format(dt))
        except Exception:
            pass
    try:
        frappe.db.sql("DELETE FROM `tabCustomer` WHERE name!='Walk-In Customer'")
        frappe.db.sql("DELETE FROM `tabSupplier`")
        # Wipe template/demo Contacts (John Vine, Smart Solutions Ltd, ...) so a
        # new shop starts with an EMPTY contact list — not another shop's data.
        frappe.db.sql("DELETE FROM `tabContact Email`")
        frappe.db.sql("DELETE FROM `tabContact Phone`")
        frappe.db.sql("DELETE FROM `tabDynamic Link` WHERE parenttype='Contact'")
        frappe.db.sql("DELETE FROM `tabContact`")
        frappe.db.sql("DELETE FROM `tabPOS Profile Item Group`")
        frappe.db.sql("DELETE FROM `tabItem Group` WHERE name!='All Item Groups'")
        frappe.db.sql("UPDATE `tabItem Group` SET lft=1,rgt=2,is_group=1,"
                      "parent_item_group='' WHERE name='All Item Groups'")
    except Exception:
        pass
    # Disable leftover demo users (e.g. john.vine@crown.test) cloned from the
    # template so they can't own/create records on this shop.
    try:
        for u in frappe.get_all("User", filters={"name": ["like", "%@crown.test"]},
                                pluck="name"):
            frappe.db.set_value("User", u, "enabled", 0)
    except Exception:
        pass
    # delete ALL restaurant data (parent + child tables)
    for dt in ("KOT Item", "KOT", "Restaurant Order Item", "Restaurant Order",
               "Restaurant Table", "Restaurant Room", "Restaurant Menu Item",
               "Restaurant Menu", "Menu Course", "Restaurant", "Order Type",
               "Production Unit"):
        try:
            frappe.db.sql("DELETE FROM `tab{0}`".format(dt))
        except Exception:
            pass
    # keep exactly ONE clean retail POS profile
    base_pos = "Retail POS"
    profs = frappe.get_all("POS Profile", pluck="name")
    if profs:
        if profs[0] != base_pos and not frappe.db.exists("POS Profile", base_pos):
            try:
                frappe.rename_doc("POS Profile", profs[0], base_pos, force=True)
            except Exception:
                pass
        for p in frappe.get_all("POS Profile", pluck="name"):
            if p != base_pos:
                try:
                    frappe.delete_doc("POS Profile", p, force=True,
                                      ignore_permissions=True)
                except Exception:
                    pass
    if keep:
        frappe.db.sql("UPDATE `tabPOS Profile` SET currency='INR', company=%s",
                      keep)
    # Clear the POS profile's item-group filter. Each shop is its OWN site, so
    # the POS must show ALL its items — a leftover group filter (Accessories,
    # Beverages…) hides the seeded business-type items.
    for tbl in ("POS Item Group", "POS Profile Item Group"):
        try:
            frappe.db.sql(
                "DELETE FROM `tab{0}` WHERE parenttype='POS Profile'".format(tbl))
        except Exception:
            pass
    # hide the restaurant workspace(s) from the Desk sidebar
    try:
        for ws in frappe.get_all(
                "Workspace", filters={"module": "Restaurant Operations"},
                pluck="name"):
            try:
                frappe.delete_doc("Workspace", ws, force=True,
                                  ignore_permissions=True)
            except Exception:
                try:
                    frappe.db.set_value("Workspace", ws, "public", 0)
                except Exception:
                    pass
    except Exception:
        pass
    frappe.db.commit()
    return "clean base: company={0} profiles={1}".format(
        keep, frappe.get_all("POS Profile", pluck="name"))


def bootstrap_retail_shop(cfg):
    """Runs ON a fresh clone of the CLEAN base: name it for this shop and seed
    the chosen starter catalog. The base is already India/INR, restaurant-free
    and has one 'Retail POS' profile, so this is light + deterministic."""
    import frappe
    d = json.loads(cfg)
    brand = (d.get("business_name") or d.get("shop_name") or "Shop").strip()

    # 1) rename the base company to the shop
    keep = _primary_company()
    if keep and brand and keep != brand and not frappe.db.exists("Company", brand):
        try:
            frappe.rename_doc("Company", keep, brand, force=True)
            keep = brand
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
    if d.get("gst") and keep:
        try:
            frappe.db.set_value("Company", keep, "tax_id", d["gst"])
        except Exception:
            pass

    # 2) rebrand POS App Config to the shop. Use DIRECT field writes so a
    # validation error on one field can't roll back the whole rebrand (which
    # left shops showing the template's "Smart Mart" name).
    for c in frappe.get_all("POS App Config", pluck="name"):
        fields = {"business_name": brand, "shop_name": brand,
                  "company_name": brand, "restaurant_name": brand}
        if d.get("phone"):
            fields["phone"] = d["phone"]
        if d.get("address"):
            fields["address"] = d["address"]
        if d.get("gst"):
            fields["gstin"] = d["gst"]
            fields["gst_number"] = d["gst"]
            fields["tax_id"] = d["gst"]
        for f, v in fields.items():
            try:
                frappe.db.set_value("POS App Config", c, f, v)
            except Exception:
                pass
    frappe.db.commit()

    # 3) rename the POS profile to the shop
    try:
        new_pos = (d.get("shop_name") or "Shop").strip() + " POS"
        profs = frappe.get_all("POS Profile", pluck="name")
        if profs and profs[0] != new_pos \
                and not frappe.db.exists("POS Profile", new_pos):
            frappe.rename_doc("POS Profile", profs[0], new_pos, force=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

    # 4) seed the chosen starter catalog (stock 0)
    try:
        custom = d.get("custom_items")
        if custom:
            _seed_from(_catalog_from_custom(custom))
        else:
            _seed_starter_data(d.get("business_type"))
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

    # 4b) RESTAURANT shop: build Menu Courses + Restaurant Menu + Restaurant +
    # Tables from the seeded dishes, and point the POS Profile at it. Each
    # restaurant is its OWN site, so the whole site IS this one restaurant.
    try:
        from aidots_hospitality.tenant.starter_data import is_restaurant_type
        if is_restaurant_type(d.get("business_type")):
            _setup_restaurant_on_site(d)
    except Exception:
        frappe.log_error(frappe.get_traceback(),
                         "restaurant site setup failed")

    # 5) write the shop profile file
    try:
        site_path = frappe.utils.get_site_path()
        with open(os.path.join(site_path, "shop_profile.json"), "w") as f:
            json.dump({"shop_name": d.get("shop_name"),
                       "business_name": brand, "phone": d.get("phone"),
                       "address": d.get("address"), "email": d.get("email"),
                       "gst": d.get("gst")}, f)
    except Exception:
        pass
    # Declutter the Desk sidebar, install the clean shop reports, and
    # create the owner's email login. All best-effort; never block boot.
    try:
        from aidots_hospitality.retail_operations.api.staff_perms import ensure_staff_roles as _esr
    except Exception:
        _esr = None
    _batch = [hide_desk_clutter, ensure_pos_sales_register, ensure_pos_item_sales]
    if _esr:
        _batch.append(_esr)
    for _fn in _batch:
        try:
            _fn()
        except Exception:
            pass
    try:
        _ensure_owner_user(d.get("email"), d.get("password"), brand)
    except Exception:
        pass

    return "bootstrapped: " + brand


def clear_shop_scope():
    """One-off: clear the POS profile item-group filter on an existing shop
    site so the POS shows ALL of the shop's items."""
    import frappe
    for tbl in ("POS Item Group", "POS Profile Item Group"):
        try:
            frappe.db.sql(
                "DELETE FROM `tab{0}` WHERE parenttype='POS Profile'".format(tbl))
        except Exception:
            pass
    frappe.db.commit()
    return "cleared item-group filter"
