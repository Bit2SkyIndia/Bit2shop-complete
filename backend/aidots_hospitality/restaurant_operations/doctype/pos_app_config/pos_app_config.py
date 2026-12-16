import frappe
from frappe.model.document import Document
from frappe import _
from frappe.utils import now_datetime


class POSAppConfig(Document):
    def validate(self):
        if not self.configured_at and self.is_configured:
            self.configured_at = now_datetime()

    def before_save(self):
        if self.is_configured and not self.configured_at:
            self.configured_at = now_datetime()
