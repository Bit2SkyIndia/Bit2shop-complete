import frappe, os

def get_context(context):
    # Redirect /order?t=<token> -> the static QR app, STAMPED with the page's
    # file mtime so every redeploy is a fresh URL (defeats the 1-year /assets
    # cache without any manual version bumping). The /order response itself is
    # no-store, so this re-runs on every scan.
    qs = frappe.request.query_string.decode() if frappe.request.query_string else ''
    try:
        p = frappe.get_app_path('aidots_hospitality', 'public', 'qr', 'index.html')
        ver = str(int(os.path.getmtime(p)))
    except Exception:
        ver = '1'
    target = '/assets/aidots_hospitality/qr/index.html'
    target += ('?' + qs + '&b=' + ver) if qs else ('?b=' + ver)
    frappe.local.flags.redirect_location = target
    raise frappe.Redirect
