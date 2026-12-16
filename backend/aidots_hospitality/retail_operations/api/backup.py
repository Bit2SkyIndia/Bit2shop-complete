import frappe
from frappe.utils import now_datetime


@frappe.whitelist()
def export_shop_data():
    """Export this shop's key data as a JSON-able dict for an in-app backup.
    Captures the things that matter when data is accidentally deleted: items +
    prices, categories, customers, outstanding khata, and shop/GST settings."""
    data = {}
    data["exported_at"] = str(now_datetime())
    data["site"] = getattr(frappe.local, "site", None)
    data["schema"] = 1

    # Company / shop profile
    comp = frappe.get_all(
        "Company", fields=["name", "default_currency", "tax_id"], limit=1)
    data["company"] = comp[0] if comp else {}

    # Branches / restaurants
    rfields = ["name"]
    for f in ["gstin", "default_tax_template", "active_menu"]:
        if frappe.db.has_column("Restaurant", f):
            rfields.append(f)
    data["restaurants"] = frappe.get_all("Restaurant", fields=rfields)

    # Categories (Item Groups) and Menu Courses
    data["item_groups"] = frappe.get_all(
        "Item Group", fields=["name", "parent_item_group", "is_group"])
    if frappe.db.exists("DocType", "Menu Course"):
        data["menu_courses"] = frappe.get_all("Menu Course", fields=["name"])

    # Items (+ selling price)
    item_fields = ["name", "item_name", "item_group", "stock_uom", "disabled"]
    for f in ["custom_pos_code", "custom_gst_rate", "custom_veg_nonveg",
              "custom_spicy", "custom_sold_out", "custom_recipe",
              "custom_comments", "custom_hsn_code"]:
        if frappe.db.has_column("Item", f):
            item_fields.append(f)
    items = frappe.get_all("Item", fields=item_fields)
    for it in items:
        it["selling_rate"] = frappe.db.get_value(
            "Item Price",
            {"item_code": it["name"], "selling": 1},
            "price_list_rate") or 0
        it["barcodes"] = frappe.get_all(
            "Item Barcode", {"parent": it["name"]}, pluck="barcode")
    data["items"] = items

    # Customers
    cfields = ["name", "customer_name", "customer_group"]
    for f in ["mobile_no", "custom_restaurant"]:
        if frappe.db.has_column("Customer", f):
            cfields.append(f)
    data["customers"] = frappe.get_all("Customer", fields=cfields)

    # Khata / outstanding credit per customer (unpaid submitted Sales Invoices)
    outs = {}
    for si in frappe.get_all(
            "Sales Invoice",
            filters={"outstanding_amount": [">", 0], "docstatus": 1},
            fields=["customer", "outstanding_amount"]):
        outs[si["customer"]] = round(
            outs.get(si["customer"], 0) + (si["outstanding_amount"] or 0), 2)
    data["khata_outstanding"] = outs

    # GST settings
    try:
        from aidots_hospitality.retail_operations.api.gst import get_gst_settings
        data["gst_settings"] = get_gst_settings()
    except Exception:
        pass

    # Bills / invoices — every sales transaction with its line items, taxes,
    # totals and payment breakdown (POS Invoice + Sales Invoice). This is the
    # "all calculation / bill entry" backup.
    invoices = []
    hdr = ["name", "customer", "customer_name", "posting_date", "posting_time",
           "net_total", "total_taxes_and_charges", "discount_amount",
           "grand_total", "rounded_total", "paid_amount", "outstanding_amount",
           "status", "is_return", "pos_profile"]
    for dt in ["POS Invoice", "Sales Invoice"]:
        hfields = [f for f in hdr if frappe.db.has_column(dt, f)]
        if frappe.db.has_column(dt, "custom_order_type"):
            hfields.append("custom_order_type")
        for inv in frappe.get_all(
                dt, filters={"docstatus": ["!=", 2]}, fields=hfields,
                order_by="creation asc"):
            inv["doctype"] = dt
            inv["items"] = frappe.get_all(
                dt + " Item", filters={"parent": inv["name"]},
                fields=["item_code", "item_name", "qty", "rate", "amount"])
            # Both doctypes keep tendered amounts in the "Sales Invoice Payment"
            # child table (fieldname `payments`).
            try:
                inv["payments"] = frappe.get_all(
                    "Sales Invoice Payment",
                    filters={"parent": inv["name"], "parenttype": dt},
                    fields=["mode_of_payment", "amount"])
            except Exception:
                inv["payments"] = []
            invoices.append(inv)
    data["invoices"] = invoices
    data["sales_total"] = round(
        sum((i.get("grand_total") or 0)
            for i in invoices if not i.get("is_return")), 2)

    data["counts"] = {
        "items": len(items),
        "customers": len(data["customers"]),
        "categories": len(data["item_groups"]),
        "khata_customers": len(outs),
        "invoices": len(invoices),
    }
    return data
