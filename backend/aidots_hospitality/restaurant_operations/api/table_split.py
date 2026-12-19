import frappe


def _ensure_split_field():
    if frappe.db.has_column("POS Invoice", "custom_split_group"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"POS Invoice": [
            {"fieldname": "custom_split_group", "label": "Split Group",
             "fieldtype": "Data", "insert_after": "custom_restaurant_table"},
        ]}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


@frappe.whitelist()
def allow_table_split():
    return {"enabled": (frappe.db.get_default("pos_allow_table_split") or "") == "1"}


@frappe.whitelist()
def set_allow_table_split(on=1):
    val = "1" if str(on).strip().lower() in ("1", "true", "yes", "on") else "0"
    frappe.db.set_default("pos_allow_table_split", val)
    frappe.db.commit()
    return {"enabled": val == "1"}


@frappe.whitelist()
def open_split(table, split_name, pos_profile=None, order_type="Dine In"):
    if not table or not split_name:
        frappe.throw("Table and split name are required.")
    _ensure_split_field()
    table_doc = frappe.get_doc("Restaurant Table", table)
    restaurant = table_doc.restaurant
    restaurant_doc = frappe.get_doc("Restaurant", restaurant)

    inv = frappe.new_doc("POS Invoice")
    inv.is_pos = 1
    inv.update_stock = 1
    inv.custom_restaurant = restaurant
    inv.custom_restaurant_table = table
    inv.custom_restaurant_room = table_doc.restaurant_room
    inv.custom_order_type = order_type or "Dine In"
    inv.custom_split_group = split_name
    if restaurant_doc.default_tax_template:
        inv.taxes_and_charges = restaurant_doc.default_tax_template

    if pos_profile:
        pos_doc = frappe.get_doc("POS Profile", pos_profile)
        inv.pos_profile = pos_profile
        if pos_doc.company:
            inv.company = pos_doc.company
        if pos_doc.customer:
            inv.customer = pos_doc.customer
        if pos_doc.selling_price_list:
            inv.selling_price_list = pos_doc.selling_price_list

    if not inv.company:
        inv.company = (frappe.defaults.get_user_default("company")
                       or frappe.db.get_single_value("Global Defaults", "default_company"))

    inv.set_missing_values()
    inv.calculate_taxes_and_totals()
    inv.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"invoice": inv.name, "split": split_name}


@frappe.whitelist()
def get_table_splits(table):
    if not table:
        return {"splits": []}
    _ensure_split_field()
    rows = frappe.get_all(
        "POS Invoice",
        filters={"custom_restaurant_table": table, "docstatus": 0},
        fields=["name", "custom_split_group", "grand_total"],
        order_by="creation asc",
    )
    splits = []
    for r in rows:
        splits.append({
            "invoice": r.name,
            "split": r.get("custom_split_group") or "",
            "total": r.get("grand_total") or 0,
        })
    return {"splits": splits}
