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

    def on_update(self):
        before = self.get_doc_before_save()
        was_approved = before.status == "approved" if before else False
        if self.status == "approved" and self.token and not was_approved:
            self.send_download_email()

    def send_download_email(self):
        base = frappe.conf.get("download_site_url")
        if base:
            link = "{0}/download.html?token={1}".format(
                base.rstrip("/"), self.token
            )
            body = (
                "<p>Your Bit2Shop download is ready.</p>"
                "<p><a href='{0}'>Download Bit2Shop</a></p>"
                "<p>This link works for 7 days.</p>"
            ).format(link)
        else:
            body = (
                "<p>Your Bit2Shop download is approved.</p>"
                "<p>Your download code: <b>{0}</b></p>"
            ).format(self.token)
        try:
            frappe.sendmail(
                recipients=[self.email],
                subject="Your Bit2Shop download link",
                message=body,
                now=True,
            )
        except Exception:
            pass
