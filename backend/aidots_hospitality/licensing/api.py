import frappe
from frappe.utils import cint, now_datetime, get_datetime
from aidots_hospitality.licensing import signing

RATE_WINDOW_SEC = 60
RATE_MAX = 10


@frappe.whitelist()
def setup_signing_keys():
    frappe.only_for("System Manager")
    public_key = signing.ensure_signing_keys()
    return {"public_key": public_key}


@frappe.whitelist(allow_guest=True)
def get_public_key():
    return {"public_key": signing.get_public_key()}


def _client_ip():
    return getattr(frappe.local, "request_ip", None) or "unknown"


def _rate_limit(bucket):
    cache = frappe.cache()
    key = "{0}:{1}".format(bucket, _client_ip())
    hits = cint(cache.get_value(key) or 0)
    if hits >= RATE_MAX:
        frappe.throw("Too many requests. Please try again shortly.")
    cache.set_value(key, hits + 1, expires_in_sec=RATE_WINDOW_SEC)


def _valid_email(email):
    email = (email or "").strip()
    return "@" in email and "." in email.split("@")[-1]


@frappe.whitelist(allow_guest=True)
def request_download(applicant_name, email, phone=None, shop_name=None):
    _rate_limit("download_request")
    email = (email or "").strip().lower()
    if not (applicant_name or "").strip():
        return {"success": False, "error": "Please enter your name."}
    if not _valid_email(email):
        return {"success": False, "error": "Please enter a valid email."}

    doc = frappe.get_doc(
        {
            "doctype": "Download Request",
            "applicant_name": applicant_name.strip(),
            "email": email,
            "phone": (phone or "").strip(),
            "shop_name": (shop_name or "").strip(),
            "status": "pending",
        }
    )
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"success": True}


@frappe.whitelist(allow_guest=True)
def download(token):
    _rate_limit("download_token")
    token = (token or "").strip()
    if not token:
        return {"success": False, "error": "Missing download token."}

    name = frappe.db.get_value("Download Request", {"token": token}, "name")
    if not name:
        return {"success": False, "error": "This download link is not valid."}

    req = frappe.db.get_value(
        "Download Request", name, ["status", "token_expiry"], as_dict=True
    )
    if req.status not in ("approved", "sent"):
        return {"success": False, "error": "This download is not approved yet."}
    if req.token_expiry and get_datetime(req.token_expiry) < now_datetime():
        return {"success": False, "error": "This download link has expired."}

    url = frappe.conf.get("installer_url")
    if not url:
        return {"success": False, "error": "Download is not available yet."}

    frappe.db.set_value(
        "Download Request", name, "status", "sent", update_modified=False
    )
    frappe.db.commit()
    return {"success": True, "url": url}
