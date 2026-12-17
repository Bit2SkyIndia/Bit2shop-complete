import frappe
from frappe.utils import now_datetime, nowdate, getdate, add_days, cint
from aidots_hospitality.licensing import signing
from aidots_hospitality.licensing.register import licensing_setting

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
    result["enforce"] = _enforcement_on()
    result["require_code"] = bool(licensing_setting("require_activation_code", 1))
    return result


def _start_trial(license_name):
    days = cint(licensing_setting("free_trial_days", 10)) or 10
    today = getdate(nowdate())
    frappe.db.set_value(
        "Shop License",
        license_name,
        {
            "status": "trial",
            "start_date": today,
            "expiry_date": add_days(today, days),
        },
        update_modified=False,
    )


def _enforcement_on():
    value = licensing_setting("enforce_licence", None)
    if value is None:
        return bool(frappe.conf.get("enforce_licence"))
    return bool(value)


def _resolve_license_for_request(shop=None):
    if shop:
        name = frappe.db.get_value(
            "Shop License", {"shop": str(shop).strip().lower()}, "name"
        )
        if name:
            return name
    user = frappe.session.user
    if user and user not in ("Guest", "Administrator"):
        email = frappe.db.get_value("User", user, "email") or user
        name = frappe.db.get_value(
            "Shop License", {"owner_email": (email or "").strip().lower()}, "name"
        )
        if name:
            return name
    return None


def check_shop_active(shop=None):
    allowed = {"active": True, "state": "active", "expiry": None, "message": ""}
    if not _enforcement_on():
        return allowed

    name = _resolve_license_for_request(shop)
    if not name:
        return allowed

    lic = frappe.db.get_value(
        "Shop License", name, ["status", "expiry_date", "grace_days"], as_dict=True
    )
    if not lic:
        return allowed

    expiry_str = str(lic.expiry_date) if lic.expiry_date else None

    if lic.status == "suspended":
        return {
            "active": False,
            "state": "suspended",
            "expiry": expiry_str,
            "message": "This shop is suspended. Please contact support.",
        }

    if lic.status == "pending":
        if bool(licensing_setting("require_activation_code", 1)):
            return {
                "active": False,
                "state": "pending",
                "expiry": expiry_str,
                "message": "Enter your activation code to start billing.",
            }
        return {"active": True, "state": "pending", "expiry": expiry_str, "message": ""}

    if not lic.expiry_date:
        return {"active": True, "state": "active", "expiry": None, "message": ""}

    today = getdate(nowdate())
    expiry = getdate(lic.expiry_date)
    grace = cint(lic.grace_days)

    if today <= expiry:
        return {"active": True, "state": "active", "expiry": expiry_str, "message": ""}

    days_past = (today - expiry).days
    if days_past <= grace:
        return {
            "active": True,
            "state": "grace",
            "expiry": expiry_str,
            "message": "Plan expired. Please renew to keep billing.",
        }

    return {
        "active": False,
        "state": "expired",
        "expiry": expiry_str,
        "message": "Plan expired. Please renew to continue billing.",
    }


def enforce_shop_active(shop=None):
    result = check_shop_active(shop)
    if not result.get("active"):
        frappe.throw(
            result.get("message") or "Your plan has expired. Please renew to continue.",
            title="Licence",
        )


def _devices(license_name):
    return frappe.get_all(
        "Shop Device",
        filters={"shop_license": license_name},
        fields=["device_id", "device_name", "last_seen"],
        order_by="last_seen asc",
    )


def _license_by_key(activation_key):
    key = (activation_key or "").strip().upper()
    if not key:
        return None
    return frappe.db.get_value("Shop License", {"activation_key": key}, "name")


@frappe.whitelist(allow_guest=True)
def activate(activation_key, device_id, device_name=None):
    _rate_limit()
    did = (device_id or "").strip()
    if not did:
        return {"success": False, "error": "Missing device id"}

    name = _license_by_key(activation_key)
    if not name:
        return {"success": False, "error": "Invalid activation key"}

    status = frappe.db.get_value("Shop License", name, "status")
    if status == "suspended":
        return {"success": False, "error": "This shop is suspended. Please contact support."}

    if status == "pending":
        _start_trial(name)

    existing = frappe.db.get_value(
        "Shop Device", {"shop_license": name, "device_id": did}, "name"
    )
    if existing:
        frappe.db.set_value(
            "Shop Device", existing, "last_seen", now_datetime(), update_modified=False
        )
    else:
        limit = cint(frappe.db.get_value("Shop License", name, "device_limit"))
        count = frappe.db.count("Shop Device", {"shop_license": name})
        if limit > 0 and count >= limit:
            return {
                "success": False,
                "error": "device_limit_reached",
                "devices": _devices(name),
            }
        frappe.get_doc(
            {
                "doctype": "Shop Device",
                "shop_license": name,
                "device_id": did,
                "device_name": device_name or "Device",
                "last_seen": now_datetime(),
            }
        ).insert(ignore_permissions=True)

    frappe.db.commit()
    result = build_signed_licence(name)
    result["success"] = True
    result["enforce"] = _enforcement_on()
    return result


@frappe.whitelist(allow_guest=True)
def list_devices(activation_key):
    _rate_limit()
    name = _license_by_key(activation_key)
    if not name:
        return {"found": False, "devices": []}
    return {"found": True, "devices": _devices(name)}


@frappe.whitelist(allow_guest=True)
def remove_device(activation_key, device_id):
    _rate_limit()
    name = _license_by_key(activation_key)
    if not name:
        return {"success": False, "error": "Invalid activation key"}

    did = (device_id or "").strip()
    existing = frappe.db.get_value(
        "Shop Device", {"shop_license": name, "device_id": did}, "name"
    )
    if existing:
        frappe.delete_doc("Shop Device", existing, ignore_permissions=True)
        frappe.db.commit()
    return {"success": True, "devices": _devices(name)}
