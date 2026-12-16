import frappe


@frappe.whitelist()
def get_item_by_barcode(barcode, warehouse=None, price_list=None):
    """Look up an item by barcode and return full details with price and stock."""
    barcode_row = frappe.db.get_value(
        "Item Barcode",
        {"barcode": barcode},
        ["parent", "barcode_type", "uom"],
        as_dict=True,
    )

    if not barcode_row:
        frappe.throw(f"No item found for barcode: {barcode}", frappe.DoesNotExistError)

    item_code = barcode_row.parent

    item = frappe.db.get_value(
        "Item",
        item_code,
        [
            "name", "item_name", "item_group", "stock_uom", "image",
            "description", "is_stock_item", "has_variants",
            "standard_rate", "valuation_rate",
        ],
        as_dict=True,
    )

    if not item:
        frappe.throw(f"Item {item_code} not found", frappe.DoesNotExistError)

    # Get price from price list
    rate = item.standard_rate or 0
    if price_list:
        price = frappe.db.get_value(
            "Item Price",
            {"item_code": item_code, "price_list": price_list, "selling": 1},
            "price_list_rate",
        )
        if price:
            rate = price

    # Get stock if warehouse specified
    actual_qty = 0
    if warehouse and item.is_stock_item:
        actual_qty = (
            frappe.db.get_value(
                "Bin",
                {"item_code": item_code, "warehouse": warehouse},
                "actual_qty",
            )
            or 0
        )

    return {
        "item_code": item.name,
        "item_name": item.item_name,
        "item_group": item.item_group,
        "uom": barcode_row.uom or item.stock_uom,
        "barcode": barcode,
        "barcode_type": barcode_row.barcode_type,
        "rate": rate,
        "actual_qty": actual_qty,
        "image": item.image,
        "description": item.description,
        "is_stock_item": item.is_stock_item,
        "has_variants": item.has_variants,
    }


@frappe.whitelist()
def get_item_barcodes(item_code):
    """Return all barcodes registered for an item."""
    barcodes = frappe.get_all(
        "Item Barcode",
        filters={"parent": item_code, "parenttype": "Item"},
        fields=["barcode", "barcode_type", "uom"],
    )
    return barcodes


@frappe.whitelist()
def search_items(query, warehouse=None, price_list=None, limit=20):
    """Search items by barcode, item_code, or item_name. Returns with stock and price."""
    query = (query or "").strip()
    if not query:
        return []

    # First try exact barcode match
    barcode_match = frappe.db.get_value(
        "Item Barcode", {"barcode": query}, "parent"
    )

    items = []

    if barcode_match:
        items = frappe.db.sql(
            """
            SELECT i.name as item_code, i.item_name, i.item_group,
                   i.stock_uom, i.image, i.standard_rate, i.is_stock_item
            FROM `tabItem` i
            WHERE i.name = %s AND i.disabled = 0
            """,
            barcode_match,
            as_dict=True,
        )
    else:
        # Search by item_code or item_name
        items = frappe.db.sql(
            """
            SELECT i.name as item_code, i.item_name, i.item_group,
                   i.stock_uom, i.image, i.standard_rate, i.is_stock_item
            FROM `tabItem` i
            WHERE i.disabled = 0
              AND (i.name LIKE %s OR i.item_name LIKE %s OR i.item_group LIKE %s)
            ORDER BY
              CASE WHEN i.name = %s THEN 0
                   WHEN i.name LIKE %s THEN 1
                   ELSE 2 END
            LIMIT %s
            """,
            (
                f"%{query}%", f"%{query}%", f"%{query}%",
                query, f"{query}%", int(limit),
            ),
            as_dict=True,
        )

    # Enrich with stock and price
    for item in items:
        item.rate = item.standard_rate or 0

        if price_list:
            price = frappe.db.get_value(
                "Item Price",
                {"item_code": item.item_code, "price_list": price_list, "selling": 1},
                "price_list_rate",
            )
            if price:
                item.rate = price

        if warehouse and item.is_stock_item:
            item.actual_qty = (
                frappe.db.get_value(
                    "Bin",
                    {"item_code": item.item_code, "warehouse": warehouse},
                    "actual_qty",
                )
                or 0
            )
        else:
            item.actual_qty = 0

        # Get barcodes
        barcodes = frappe.get_all(
            "Item Barcode",
            filters={"parent": item.item_code},
            fields=["barcode"],
            pluck="barcode",
        )
        item.barcodes = barcodes

    return items
