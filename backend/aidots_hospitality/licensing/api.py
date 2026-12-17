import frappe
from aidots_hospitality.licensing import signing


@frappe.whitelist()
def setup_signing_keys():
    frappe.only_for("System Manager")
    public_key = signing.ensure_signing_keys()
    return {"public_key": public_key}


@frappe.whitelist(allow_guest=True)
def get_public_key():
    return {"public_key": signing.get_public_key()}
