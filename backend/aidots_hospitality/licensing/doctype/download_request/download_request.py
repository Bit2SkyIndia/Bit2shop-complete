import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime
import secrets


class DownloadRequest(Document):
    def validate(self):
        self.normalise_email()
        self.set_token()

    def normalise_email(self):
        if self.email:
            self.email = self.email.strip().lower()

    def set_token(self):
        if self.status == "approved" and not self.token:
            self.token = secrets.token_urlsafe(24)
            self.token_expiry = add_days(now_datetime(), 7)
