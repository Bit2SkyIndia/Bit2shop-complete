import frappe
from frappe.model.document import Document


class RestaurantMenu(Document):
    def validate(self):
        """Set rate from Item's standard_rate if not provided"""
        for d in self.items:
            if not d.rate:
                d.rate = frappe.db.get_value("Item", d.item, "standard_rate")

    def on_update(self):
        """Sync Price List"""
        self.make_price_list()

    def on_trash(self):
        """Clear prices when menu is deleted"""
        self.clear_item_price()

    def clear_item_price(self, price_list=None):
        """Clear all item prices for this menu"""
        if not price_list:
            price_list_doc = self.get_price_list()
            if price_list_doc:
                price_list = price_list_doc.name
        if price_list:
            frappe.db.sql("DELETE FROM `tabItem Price` WHERE price_list = %s", price_list)

    def make_price_list(self):
        """Create/update price list for menu"""
        price_list = self.get_price_list()
        self.db_set("price_list", price_list.name)

        # Delete old items
        self.clear_item_price(price_list.name)

        # Create new item prices
        for d in self.items:
            if d.item and d.rate:
                frappe.get_doc(
                    dict(
                        doctype="Item Price",
                        price_list=price_list.name,
                        item_code=d.item,
                        price_list_rate=d.rate,
                    )
                ).insert(ignore_permissions=True)

    def get_price_list(self):
        """Create price list for menu if missing"""
        price_list_name = frappe.db.get_value(
            "Price List", dict(restaurant_menu=self.name)
        )
        if price_list_name:
            price_list = frappe.get_doc("Price List", price_list_name)
        else:
            price_list = frappe.new_doc("Price List")
            price_list.restaurant_menu = self.name
            price_list.price_list_name = self.name

        price_list.enabled = 1
        price_list.selling = 1
        price_list.save(ignore_permissions=True)

        return price_list
