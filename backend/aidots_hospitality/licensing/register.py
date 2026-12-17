import frappe


def licensing_setting(field, default):
    try:
        value = frappe.db.get_single_value("Licensing Settings", field)
    except Exception:
        value = None
    if value is None:
        return default
    return value


def ensure_pending_license(shop, owner_email=None, shop_name=None):
    shop = (shop or "").strip().lower()
    if not shop:
        return None
    existing = frappe.db.get_value("Shop License", {"shop": shop}, "name")
    if existing:
        return existing
    doc = frappe.get_doc(
        {
            "doctype": "Shop License",
            "shop": shop,
            "shop_name": shop_name or shop,
            "owner_email": (owner_email or "").strip().lower(),
            "plan": "trial",
            "status": "pending",
        }
    )
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return doc.name
