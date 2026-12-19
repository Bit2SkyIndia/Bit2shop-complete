import frappe

no_cache = 1


def get_context(context):
    context.no_header = 1
    context.no_sidebar = 1
    context.no_navbar = 1
    context.data = None
    context.error = None

    token = frappe.form_dict.get("r")
    if not token:
        context.error = "This receipt link is incomplete."
        return

    from aidots_hospitality.restaurant_operations.api.receipt import (
        get_receipt_payload, _service_user,
    )
    try:
        frappe.set_user(_service_user())
        data = get_receipt_payload(token)
    except Exception:
        data = None

    if not data:
        context.error = "Receipt not found. The link may be wrong or removed."
        return

    context.data = data
