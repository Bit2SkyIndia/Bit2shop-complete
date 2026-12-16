import frappe
from frappe.model.document import Document
from frappe import _


class Restaurant(Document):
    def validate(self):
        """Validation logic before saving"""
        self.validate_timings()
        self.validate_gstin()
        self.validate_invoice_prefix()

    def validate_timings(self):
        """Ensure closing time is after opening time"""
        if self.opening_time and self.closing_time:
            if self.opening_time >= self.closing_time:
                frappe.throw(_("Closing time must be after opening time"))

    def validate_gstin(self):
        """Basic GSTIN validation for India"""
        if self.gstin:
            # Remove spaces and convert to uppercase
            self.gstin = self.gstin.replace(" ", "").upper()

            # GSTIN should be 15 characters
            if len(self.gstin) != 15:
                frappe.throw(_("GSTIN must be 15 characters"))

            # Basic format check
            import re
            pattern = r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$'
            if not re.match(pattern, self.gstin):
                frappe.throw(_("Invalid GSTIN format"))

    def validate_invoice_prefix(self):
        """Ensure invoice prefix is unique across restaurants"""
        if self.invoice_series_prefix:
            existing = frappe.db.exists(
                "Restaurant",
                {
                    "invoice_series_prefix": self.invoice_series_prefix,
                    "name": ("!=", self.name)
                }
            )
            if existing:
                frappe.throw(_("Invoice Series Prefix '{0}' is already used by another restaurant").format(
                    self.invoice_series_prefix
                ))
