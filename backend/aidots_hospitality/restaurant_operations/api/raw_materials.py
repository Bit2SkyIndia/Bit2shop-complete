import frappe


@frappe.whitelist()
def get_raw_materials():
    """List raw-material items (item_group "Raw Material") with their TOTAL stock
    across all warehouses.

    Uses raw SQL on purpose so it bypasses the per-branch Item
    permission_query_conditions filter (which references a custom_restaurant
    column that does not exist on every shop, breaking the normal Item list
    query). Raw materials are shop-wide, so no per-branch scoping is needed.
    """
    return frappe.db.sql(
        """
        SELECT
            i.item_code,
            i.item_name,
            i.stock_uom,
            i.valuation_rate,
            COALESCE(
                (SELECT SUM(b.actual_qty) FROM `tabBin` b
                 WHERE b.item_code = i.item_code),
                0
            ) AS actual_qty
        FROM `tabItem` i
        WHERE i.item_group = %s AND i.disabled = 0
        ORDER BY i.item_name
        """,
        ("Raw Material",),
        as_dict=True,
    )
