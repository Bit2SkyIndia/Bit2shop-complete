import frappe


def block_shop_desk():
    if not frappe.conf.get("is_shop_site"):
        return
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    path = request.path or ""
    if path != "/app" and not path.startswith("/app/"):
        return
    user = getattr(frappe.session, "user", None)
    if user in (None, "", "Guest", "Administrator"):
        return
    frappe.local.flags.redirect_location = "/login"
    raise frappe.Redirect
