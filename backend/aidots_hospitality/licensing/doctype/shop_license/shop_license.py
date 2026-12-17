import frappe
from frappe.model.document import Document
from frappe import _
from frappe.utils import add_days, getdate
import secrets

PLAN_DAYS = {
    "trial": 14,
    "1yr_no_printer": 365,
    "1yr_printer": 365,
    "3yr_printer": 1095,
}

KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class ShopLicense(Document):
    def validate(self):
        self.normalise_fields()
        self.set_activation_key()
        self.set_expiry_from_plan()
        self.check_dates()

    def normalise_fields(self):
        if self.owner_email:
            self.owner_email = self.owner_email.strip().lower()
        if self.shop:
            self.shop = self.shop.strip().lower()

    def set_activation_key(self):
        if not self.activation_key:
            self.activation_key = generate_activation_key()

    def set_expiry_from_plan(self):
        if self.start_date and not self.expiry_date and self.plan in PLAN_DAYS:
            self.expiry_date = add_days(getdate(self.start_date), PLAN_DAYS[self.plan])

    def check_dates(self):
        if self.start_date and self.expiry_date:
            if getdate(self.expiry_date) < getdate(self.start_date):
                frappe.throw(_("Expiry date cannot be before start date"))


def generate_activation_key():
    while True:
        block = "".join(secrets.choice(KEY_ALPHABET) for _ in range(8))
        key = "B2S-{0}-{1}".format(block[:4], block[4:])
        if not frappe.db.exists("Shop License", {"activation_key": key}):
            return key
