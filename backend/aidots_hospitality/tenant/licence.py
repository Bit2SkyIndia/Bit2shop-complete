import frappe
from frappe.utils import now_datetime, cint
from aidots_hospitality.licensing import signing

RATE_WINDOW_SEC = 60
RATE_MAX = 30


def _client_ip():
    return getattr(frappe.local, "request_ip", None) or "unknown"


def _rate_limit():
    cache = frappe.cache()
    key = "licence_get_rate:" + _client_ip()
    hits = cint(cache.get_value(key) or 0)
    if hits >= RATE_MAX:
        frappe.throw("Too many requests. Please try again shortly.")
    cache.set_value(key, hits + 1, expires_in_sec=RATE_WINDOW_SEC)


def _find_license(identifier):
    raw = (identifier or "").strip()
    if not raw:
        return None
    name = frappe.db.get_value("Shop License", {"activation_key": raw.upper()}, "name")
    if name:
        return name
    low = raw.lower()
    for field in ("shop", "owner_email"):
        name = frappe.db.get_value("Shop License", {field: low}, "name")
        if name:
            return name
    return None


def build_signed_licence(license_name):
    lic = frappe.get_doc("Shop License", license_name)
    device_ids = frappe.get_all(
        "Shop Device", filters={"shop_license": license_name}, pluck="device_id"
    )
    payload = {
        "shop": lic.shop,
        "plan": lic.plan,
        "status": lic.status,
        "start_date": str(lic.start_date) if lic.start_date else None,
        "expiry_date": str(lic.expiry_date) if lic.expiry_date else None,
        "grace_days": cint(lic.grace_days),
        "device_limit": cint(lic.device_limit),
        "device_ids": sorted(device_ids),
        "issued_at": now_datetime().isoformat(),
    }
    return {"licence": payload, "signature": signing.sign_payload(payload)}


@frappe.whitelist(allow_guest=True)
def get_licence(identifier, activation_key=None):
    _rate_limit()
    name = _find_license(identifier)
    if not name:
        return {"found": False}

    if activation_key:
        real = frappe.db.get_value("Shop License", name, "activation_key")
        if (activation_key or "").strip().upper() != (real or ""):
            return {"found": False}

    frappe.db.set_value(
        "Shop License", name, "last_online_check", now_datetime(), update_modified=False
    )
    result = build_signed_licence(name)
    result["found"] = True
    return result
