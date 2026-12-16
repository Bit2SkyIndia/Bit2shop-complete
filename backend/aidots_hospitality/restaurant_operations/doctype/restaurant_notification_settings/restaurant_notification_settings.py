import frappe
from frappe import _
from frappe.model.document import Document


class RestaurantNotificationSettings(Document):
    def validate(self):
        self.validate_sms_settings()
        self.validate_whatsapp_settings()

    def validate_sms_settings(self):
        """Validate SMS provider settings"""
        if self.sms_enabled:
            if not self.sms_provider:
                frappe.throw(_("Please select an SMS provider"))
            if not self.sms_api_key:
                frappe.throw(_("Please enter SMS API Key"))
            if self.sms_provider == "MSG91" and not self.sms_sender_id:
                frappe.throw(_("Sender ID is required for MSG91"))
            if self.sms_provider == "Twilio" and not self.sms_auth_token:
                frappe.throw(_("Auth Token is required for Twilio"))

    def validate_whatsapp_settings(self):
        """Validate WhatsApp provider settings"""
        if self.whatsapp_enabled:
            if not self.whatsapp_provider:
                frappe.throw(_("Please select a WhatsApp provider"))
            if not self.whatsapp_api_key:
                frappe.throw(_("Please enter WhatsApp API Key"))


def get_notification_settings(restaurant):
    """Get notification settings for a restaurant"""
    if frappe.db.exists("Restaurant Notification Settings", restaurant):
        return frappe.get_doc("Restaurant Notification Settings", restaurant)
    return None


def format_message(template, **kwargs):
    """Format message template with variables"""
    if not template:
        return None

    try:
        return template.format(**kwargs)
    except KeyError as e:
        frappe.log_error(f"Missing template variable: {e}", "Notification Template Error")
        return template
