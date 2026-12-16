import re
import frappe
from frappe.model.document import Document
from frappe.model.naming import make_autoname


class RestaurantTable(Document):
    def autoname(self):
        """Generate table name like RESTAURANT-01, RESTAURANT-02"""
        if self.restaurant:
            prefix = re.sub(r"-+", "-", self.restaurant.replace(" ", "-"))
            self.name = make_autoname(prefix + "-.##")

    def validate(self):
        """Validate table settings"""
        self.validate_seating()

    def validate_seating(self):
        """Ensure minimum seating is less than or equal to total seats"""
        if self.minimum_seating and self.no_of_seats:
            if self.minimum_seating > self.no_of_seats:
                frappe.throw("Minimum seating cannot be greater than total seats")
