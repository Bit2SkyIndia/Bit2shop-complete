import frappe
from frappe.model.document import Document


class OrderType(Document):
    def validate(self):
        if self.is_default:
            # Unset other defaults
            frappe.db.sql("""
                UPDATE `tabOrder Type`
                SET is_default = 0
                WHERE name != %s AND is_default = 1
            """, self.name)

    def on_trash(self):
        if self.is_default:
            frappe.throw("Cannot delete the default order type. Set another as default first.")


@frappe.whitelist()
def get_order_types(enabled_only=True):
    """Get all order types"""
    filters = {}
    if enabled_only:
        filters["enabled"] = 1

    return frappe.get_all(
        "Order Type",
        filters=filters,
        fields=[
            "name", "order_type_name", "icon", "is_default", "enabled",
            "requires_table", "requires_customer", "requires_address",
            "requires_phone", "auto_generate_kot", "default_price_list",
            "tax_template", "default_mode_of_payment"
        ],
        order_by="is_default desc, order_type_name asc"
    )


@frappe.whitelist()
def get_default_order_type():
    """Get the default order type"""
    default = frappe.db.get_value(
        "Order Type",
        {"is_default": 1, "enabled": 1},
        ["name", "order_type_name", "requires_table"],
        as_dict=True
    )

    if not default:
        # Return first enabled order type
        default = frappe.db.get_value(
            "Order Type",
            {"enabled": 1},
            ["name", "order_type_name", "requires_table"],
            as_dict=True
        )

    return default
