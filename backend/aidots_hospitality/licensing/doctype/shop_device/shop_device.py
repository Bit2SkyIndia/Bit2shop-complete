import frappe
from frappe.model.document import Document
from frappe import _


class ShopDevice(Document):
    def validate(self):
        self.check_duplicate()

    def check_duplicate(self):
        if not (self.shop_license and self.device_id):
            return
        existing = frappe.db.exists(
            "Shop Device",
            {
                "shop_license": self.shop_license,
                "device_id": self.device_id,
                "name": ("!=", self.name),
            },
        )
        if existing:
            frappe.throw(_("This device is already registered for this shop"))
