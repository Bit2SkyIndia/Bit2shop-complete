# =============================================================================
#  setup_web_ordering.py  —  one-time setup, run in `bench console`
#  -----------------------------------------------------------------------------
#  Adds the QR-token fields to Restaurant Table, gives every table a unique
#  opaque token, and prints the QR link for each. Safe to re-run (idempotent).
#
#  HOW TO RUN (on the server):
#     cd ~/frappe-bench
#     bench --site meistani-ichai.20-244-105-64.sslip.io console
#     >>> exec(open('apps/<your_app>/web_ordering_setup.py').read())
#  (or paste the whole thing). It wraps everything in run() because the console
#  loses closures when code is piped in.
# =============================================================================
import frappe, secrets

def run():
    site_host = frappe.local.site  # e.g. meistani-ichai.20-244-105-64.sslip.io

    def ensure_field(dt, fieldname, label, fieldtype, default=None, insert_after=None):
        if frappe.db.exists("Custom Field", {"dt": dt, "fieldname": fieldname}):
            return
        frappe.get_doc({
            "doctype": "Custom Field", "dt": dt, "fieldname": fieldname,
            "label": label, "fieldtype": fieldtype,
            "default": default, "insert_after": insert_after, "read_only": 0,
        }).insert(ignore_permissions=True)
        print("  + added %s.%s" % (dt, fieldname))

    # 1) fields on Restaurant Table
    ensure_field("Restaurant Table", "custom_web_token", "Web QR Token", "Data")
    ensure_field("Restaurant Table", "custom_web_enabled", "Online Ordering", "Check", default="1")
    # 2) optional: Google review link on Restaurant
    ensure_field("Restaurant", "custom_google_review_url", "Google Review URL", "Data")
    frappe.db.commit()

    # 3) give every table a token + print its QR URL
    tables = frappe.get_all("Restaurant Table", fields=["name", "custom_web_token"])
    print("\n=== QR LINKS (put each behind that table's QR code) ===")
    for t in tables:
        tok = t.custom_web_token
        if not tok:
            tok = secrets.token_urlsafe(8)
            frappe.db.set_value("Restaurant Table", t.name, "custom_web_token", tok)
        # ordering website is served by this same site at /order (see INSTALL.md)
        print("  %-16s  https://%s/order?t=%s" % (t.name, site_host, tok))
    frappe.db.commit()
    print("\nDone. Re-run anytime; existing tokens are kept.")

run()
