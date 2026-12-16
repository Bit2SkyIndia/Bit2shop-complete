import frappe


def get_context(context):
    # Admin-only: this lists ALL tenant sites, so it must not be public.
    if frappe.session.user != "Administrator":
        raise frappe.PermissionError("Only the Administrator can view shops.")

    from aidots_hospitality.tenant.api import list_shops
    data = list_shops()

    infra = {
        "easypos-erp.centralindia.cloudapp.azure.com": "Restaurant + coordinator",
        "dhiraj.20-244-105-64.sslip.io": "Retail template",
    }
    rows = []
    for s in data["sites"]:
        rows.append({
            "site": s,
            "kind": infra.get(s, "Shop"),
            "is_shop": s not in infra,
        })

    context.no_cache = 1
    context.total = data["count"]
    context.shop_count = sum(1 for r in rows if r["is_shop"])
    context.rows = rows
    return context
