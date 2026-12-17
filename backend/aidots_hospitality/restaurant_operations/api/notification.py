import frappe
from frappe import _
import requests
import json


@frappe.whitelist()
def send_sms(restaurant, mobile_number, message):
    """Send SMS using configured provider"""
    settings = get_notification_settings(restaurant)
    if not settings or not settings.sms_enabled:
        return {"status": "skipped", "message": "SMS not enabled"}

    if not mobile_number:
        return {"status": "error", "message": "No mobile number provided"}

    # Clean mobile number
    mobile_number = clean_mobile_number(mobile_number)

    provider = settings.sms_provider
    try:
        if provider == "MSG91":
            return send_sms_msg91(settings, mobile_number, message)
        elif provider == "Twilio":
            return send_sms_twilio(settings, mobile_number, message)
        elif provider == "Frappe SMS":
            return send_sms_frappe(mobile_number, message)
        else:
            return {"status": "error", "message": f"Unknown SMS provider: {provider}"}
    except Exception as e:
        frappe.log_error(f"SMS Error: {str(e)}", "SMS Notification Error")
        return {"status": "error", "message": str(e)}


@frappe.whitelist()
def send_whatsapp(restaurant, mobile_number, message, template_name=None, template_params=None):
    """Send WhatsApp message using configured provider"""
    settings = get_notification_settings(restaurant)
    if not settings or not settings.whatsapp_enabled:
        return {"status": "skipped", "message": "WhatsApp not enabled"}

    if not mobile_number:
        return {"status": "error", "message": "No mobile number provided"}

    # Clean mobile number
    mobile_number = clean_mobile_number(mobile_number)

    provider = settings.whatsapp_provider
    try:
        if provider == "Twilio":
            return send_whatsapp_twilio(settings, mobile_number, message)
        elif provider == "Gupshup":
            return send_whatsapp_gupshup(settings, mobile_number, message)
        elif provider == "Meta Cloud API":
            return send_whatsapp_meta(settings, mobile_number, message, template_name, template_params)
        else:
            return {"status": "error", "message": f"Unknown WhatsApp provider: {provider}"}
    except Exception as e:
        frappe.log_error(f"WhatsApp Error: {str(e)}", "WhatsApp Notification Error")
        return {"status": "error", "message": str(e)}


def clean_mobile_number(mobile_number):
    """Clean and format mobile number"""
    if not mobile_number:
        return None
    # Remove spaces, dashes, brackets
    cleaned = ''.join(filter(str.isdigit, str(mobile_number)))
    # Add country code if not present (assuming India)
    if len(cleaned) == 10:
        cleaned = "91" + cleaned
    return cleaned


def get_notification_settings(restaurant):
    """Get notification settings for a restaurant"""
    if frappe.db.exists("Restaurant Notification Settings", restaurant):
        return frappe.get_doc("Restaurant Notification Settings", restaurant)
    return None


# ==================== MSG91 SMS ====================
def send_sms_msg91(settings, mobile_number, message):
    """Send SMS using MSG91 API"""
    api_key = settings.get_password("sms_api_key")
    sender_id = settings.sms_sender_id

    url = "https://control.msg91.com/api/v5/flow/"

    # MSG91 uses flow-based API, but we can also use simple send API
    # Using simple send API for flexibility
    simple_url = f"https://api.msg91.com/api/v2/sendsms"

    headers = {
        "authkey": api_key,
        "Content-Type": "application/json"
    }

    payload = {
        "sender": sender_id,
        "route": "4",  # Transactional route
        "country": "91",
        "sms": [
            {
                "message": message,
                "to": [mobile_number]
            }
        ]
    }

    response = requests.post(simple_url, headers=headers, json=payload)

    if response.status_code == 200:
        return {"status": "success", "message": "SMS sent via MSG91", "response": response.json()}
    else:
        return {"status": "error", "message": f"MSG91 error: {response.text}"}


# ==================== Twilio SMS ====================
def send_sms_twilio(settings, mobile_number, message):
    """Send SMS using Twilio API"""
    account_sid = settings.get_password("sms_api_key")
    auth_token = settings.get_password("sms_auth_token")

    # You need to configure Twilio phone number in settings
    # For now, we'll use a placeholder
    from_number = frappe.db.get_single_value("SMS Settings", "sms_gateway_url") or "+1234567890"

    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"

    payload = {
        "Body": message,
        "From": from_number,
        "To": f"+{mobile_number}"
    }

    response = requests.post(url, data=payload, auth=(account_sid, auth_token))

    if response.status_code in [200, 201]:
        return {"status": "success", "message": "SMS sent via Twilio", "sid": response.json().get("sid")}
    else:
        return {"status": "error", "message": f"Twilio error: {response.text}"}


# ==================== Frappe SMS ====================
def send_sms_frappe(mobile_number, message):
    """Send SMS using Frappe's built-in SMS gateway"""
    try:
        from frappe.core.doctype.sms_settings.sms_settings import send_sms as frappe_send_sms
        frappe_send_sms([mobile_number], message)
        return {"status": "success", "message": "SMS sent via Frappe SMS"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ==================== Twilio WhatsApp ====================
def send_whatsapp_twilio(settings, mobile_number, message):
    """Send WhatsApp message using Twilio"""
    account_sid = settings.get_password("whatsapp_api_key")
    auth_token = settings.get_password("sms_auth_token")  # Reuse Twilio auth token

    # Twilio WhatsApp sandbox number or your WhatsApp business number
    from_number = settings.whatsapp_business_account_id or "whatsapp:+14155238886"

    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"

    payload = {
        "Body": message,
        "From": f"whatsapp:{from_number}",
        "To": f"whatsapp:+{mobile_number}"
    }

    response = requests.post(url, data=payload, auth=(account_sid, auth_token))

    if response.status_code in [200, 201]:
        return {"status": "success", "message": "WhatsApp sent via Twilio", "sid": response.json().get("sid")}
    else:
        return {"status": "error", "message": f"Twilio WhatsApp error: {response.text}"}


# ==================== Gupshup WhatsApp ====================
def send_whatsapp_gupshup(settings, mobile_number, message):
    """Send WhatsApp message using Gupshup"""
    api_key = settings.get_password("whatsapp_api_key")
    source_number = settings.whatsapp_business_account_id

    url = "https://api.gupshup.io/sm/api/v1/msg"

    headers = {
        "apikey": api_key,
        "Content-Type": "application/x-www-form-urlencoded"
    }

    payload = {
        "channel": "whatsapp",
        "source": source_number,
        "destination": mobile_number,
        "message": json.dumps({"type": "text", "text": message}),
        "src.name": settings.restaurant
    }

    response = requests.post(url, headers=headers, data=payload)

    if response.status_code == 200:
        result = response.json()
        if result.get("status") == "submitted":
            return {"status": "success", "message": "WhatsApp sent via Gupshup", "messageId": result.get("messageId")}
        else:
            return {"status": "error", "message": f"Gupshup error: {result}"}
    else:
        return {"status": "error", "message": f"Gupshup error: {response.text}"}


# ==================== Meta Cloud API WhatsApp ====================
def send_whatsapp_meta(settings, mobile_number, message, template_name=None, template_params=None):
    """Send WhatsApp message using Meta Cloud API"""
    access_token = settings.get_password("whatsapp_api_key")
    phone_number_id = settings.whatsapp_phone_number_id

    url = f"https://graph.facebook.com/v18.0/{phone_number_id}/messages"

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }

    # Meta requires approved templates for business messages
    if template_name:
        payload = {
            "messaging_product": "whatsapp",
            "to": mobile_number,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": "en"},
                "components": template_params or []
            }
        }
    else:
        # Simple text message (only works if customer initiated conversation)
        payload = {
            "messaging_product": "whatsapp",
            "to": mobile_number,
            "type": "text",
            "text": {"body": message}
        }

    response = requests.post(url, headers=headers, json=payload)

    if response.status_code == 200:
        return {"status": "success", "message": "WhatsApp sent via Meta", "response": response.json()}
    else:
        return {"status": "error", "message": f"Meta API error: {response.text}"}


# ==================== Email ====================
def send_email_notification(recipient, subject, message, restaurant_name=None, queue_status_url=None):
    """Send email notification using Frappe's built-in email"""
    try:
        # Build tracking button HTML if URL provided
        tracking_html = ""
        if queue_status_url:
            tracking_html = f"""
                <div style="text-align: center; margin: 24px 0;">
                    <a href="{queue_status_url}" style="
                        display: inline-block;
                        background: #FF5722;
                        color: white;
                        padding: 14px 32px;
                        border-radius: 8px;
                        text-decoration: none;
                        font-weight: 600;
                        font-size: 16px;
                    ">Track Your Position</a>
                </div>
                <p style="font-size: 13px; color: #888; text-align: center;">
                    Or open this link: <a href="{queue_status_url}" style="color: #FF5722;">{queue_status_url}</a>
                </p>
            """

        frappe.sendmail(
            recipients=[recipient],
            subject=subject,
            message=f"""
            <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 500px; margin: 0 auto; padding: 20px;">
                <h2 style="color: #FF5722; margin-bottom: 16px;">{restaurant_name or 'Restaurant'}</h2>
                <p style="font-size: 16px; line-height: 1.6; color: #333;">{message}</p>
                {tracking_html}
                <hr style="border: none; border-top: 1px solid #eee; margin: 24px 0;">
                <p style="font-size: 12px; color: #999;">Sent from Bit2Shop Queue Management</p>
            </div>
            """,
            now=True
        )
        return {"status": "success", "message": f"Email sent to {recipient}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ==================== High-Level Notification Functions ====================

@frappe.whitelist()
def notify_queue_ready(queue_entry_name, table_name=None):
    """Send notification when table is ready for queue entry"""
    queue_entry = frappe.get_doc("Queue Entry", queue_entry_name)

    if not queue_entry.mobile_number and not queue_entry.email:
        return {"status": "skipped", "message": "No contact info (phone or email)"}

    restaurant_name = queue_entry.restaurant
    default_message = f"Hi {queue_entry.customer_name}, your table is ready at {restaurant_name}! Please proceed to the host stand."

    settings = get_notification_settings(queue_entry.restaurant)

    # Build message from template if settings exist, otherwise use default
    if settings and settings.queue_ready_template:
        message = format_template(
            settings.queue_ready_template,
            customer_name=queue_entry.customer_name,
            party_size=queue_entry.party_size,
            table_name=table_name or "your table",
            restaurant_name=restaurant_name,
            queue_position=queue_entry.queue_position or 0,
            wait_time=queue_entry.estimated_wait_time or 0
        )
    else:
        message = default_message

    # Try WhatsApp first, fallback to SMS, then email
    result = {"status": "skipped"}

    if settings and settings.whatsapp_enabled and queue_entry.mobile_number:
        # Use approved template for business-initiated messages
        template_params = [
            {"type": "body", "parameters": [
                {"type": "text", "text": queue_entry.customer_name or "Guest"},
                {"type": "text", "text": restaurant_name},
                {"type": "text", "text": table_name or "your table"},
            ]}
        ]
        result = send_whatsapp(
            queue_entry.restaurant, queue_entry.mobile_number, message,
            template_name="queue_table_ready", template_params=template_params
        )

    if result.get("status") != "success" and settings and settings.sms_enabled and queue_entry.mobile_number:
        result = send_sms(queue_entry.restaurant, queue_entry.mobile_number, message)

    # Build queue status tracking URL (use host_name to avoid :8000 with reverse proxies)
    base_url = frappe.get_site_config().get("host_name") or frappe.utils.get_url()
    status_url = f"{base_url}/queue-status?id={queue_entry.name}"

    # Fallback to email (works without Restaurant Notification Settings)
    if result.get("status") != "success" and queue_entry.email:
        result = send_email_notification(
            recipient=queue_entry.email,
            subject=f"Your table is ready - {restaurant_name}",
            message=message,
            restaurant_name=restaurant_name,
            queue_status_url=status_url
        )

    # Log the notification
    recipient = queue_entry.mobile_number or queue_entry.email or "unknown"
    log_notification(queue_entry.restaurant, "Queue Ready", recipient, message, result)

    return result


@frappe.whitelist()
def notify_reservation_confirmed(reservation_name):
    """Send confirmation notification for reservation"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if not reservation.mobile_number:
        return {"status": "skipped", "message": "No mobile number"}

    settings = get_notification_settings(reservation.restaurant)
    if not settings:
        return {"status": "skipped", "message": "Notification settings not configured"}

    restaurant = frappe.get_doc("Restaurant", reservation.restaurant)

    # Format time
    from frappe.utils import formatdate, format_time
    formatted_date = formatdate(reservation.reservation_date, "d MMM, YYYY")
    formatted_time = str(reservation.reservation_time)[:5]  # HH:MM

    message = format_template(
        settings.reservation_confirm_template,
        customer_name=reservation.customer_name,
        party_size=reservation.party_size,
        date=formatted_date,
        time=formatted_time,
        restaurant_name=restaurant.name,
        table_name=reservation.assigned_table or ""
    )

    # Try WhatsApp first, fallback to SMS
    result = {"status": "skipped"}

    if settings.whatsapp_enabled:
        result = send_whatsapp(reservation.restaurant, reservation.mobile_number, message)

    if result.get("status") != "success" and settings.sms_enabled:
        result = send_sms(reservation.restaurant, reservation.mobile_number, message)

    # Log the notification
    log_notification(reservation.restaurant, "Reservation Confirmed", reservation.mobile_number, message, result)

    return result


@frappe.whitelist()
def notify_reservation_reminder(reservation_name):
    """Send reminder notification for upcoming reservation"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if not reservation.mobile_number:
        return {"status": "skipped", "message": "No mobile number"}

    settings = get_notification_settings(reservation.restaurant)
    if not settings or not settings.send_reservation_reminder:
        return {"status": "skipped", "message": "Reminders not enabled"}

    restaurant = frappe.get_doc("Restaurant", reservation.restaurant)

    # Format time
    formatted_time = str(reservation.reservation_time)[:5]

    message = format_template(
        settings.reservation_reminder_template,
        customer_name=reservation.customer_name,
        party_size=reservation.party_size,
        time=formatted_time,
        restaurant_name=restaurant.name,
        table_name=reservation.assigned_table or ""
    )

    # Try WhatsApp first, fallback to SMS
    result = {"status": "skipped"}

    if settings.whatsapp_enabled:
        result = send_whatsapp(reservation.restaurant, reservation.mobile_number, message)

    if result.get("status") != "success" and settings.sms_enabled:
        result = send_sms(reservation.restaurant, reservation.mobile_number, message)

    # Mark reminder as sent
    reservation.db_set("reminder_sent", 1)

    # Log the notification
    log_notification(reservation.restaurant, "Reservation Reminder", reservation.mobile_number, message, result)

    return result


@frappe.whitelist()
def notify_reservation_cancelled(reservation_name):
    """Send cancellation notification for reservation"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if not reservation.mobile_number:
        return {"status": "skipped", "message": "No mobile number"}

    settings = get_notification_settings(reservation.restaurant)
    if not settings:
        return {"status": "skipped", "message": "Notification settings not configured"}

    restaurant = frappe.get_doc("Restaurant", reservation.restaurant)

    # Format date/time
    from frappe.utils import formatdate
    formatted_date = formatdate(reservation.reservation_date, "d MMM, YYYY")
    formatted_time = str(reservation.reservation_time)[:5]

    message = format_template(
        settings.reservation_cancel_template,
        customer_name=reservation.customer_name,
        party_size=reservation.party_size,
        date=formatted_date,
        time=formatted_time,
        restaurant_name=restaurant.name
    )

    # Try WhatsApp first, fallback to SMS
    result = {"status": "skipped"}

    if settings.whatsapp_enabled:
        result = send_whatsapp(reservation.restaurant, reservation.mobile_number, message)

    if result.get("status") != "success" and settings.sms_enabled:
        result = send_sms(reservation.restaurant, reservation.mobile_number, message)

    # Log the notification
    log_notification(reservation.restaurant, "Reservation Cancelled", reservation.mobile_number, message, result)

    return result


def format_template(template, **kwargs):
    """Format message template with provided variables"""
    if not template:
        return ""

    # Set default values for missing keys
    defaults = {
        'customer_name': 'Guest',
        'party_size': '',
        'table_name': '',
        'time': '',
        'date': '',
        'restaurant_name': '',
        'queue_position': '',
        'wait_time': ''
    }

    for key, default_value in defaults.items():
        if key not in kwargs or kwargs[key] is None:
            kwargs[key] = default_value

    try:
        return template.format(**kwargs)
    except KeyError as e:
        frappe.log_error(f"Template formatting error: {e}", "Notification Template Error")
        return template


def log_notification(restaurant, notification_type, mobile_number, message, result):
    """Log notification for tracking"""
    try:
        frappe.get_doc({
            "doctype": "Comment",
            "comment_type": "Info",
            "reference_doctype": "Restaurant",
            "reference_name": restaurant,
            "content": f"<b>{notification_type}</b> to {mobile_number}<br>Status: {result.get('status')}<br>Message: {message[:100]}..."
        }).insert(ignore_permissions=True)
    except Exception:
        pass  # Don't fail if logging fails


@frappe.whitelist()
def get_notification_status(restaurant):
    """Get notification configuration status for a restaurant"""
    settings = get_notification_settings(restaurant)

    if not settings:
        return {
            "configured": False,
            "sms_enabled": False,
            "whatsapp_enabled": False
        }

    return {
        "configured": True,
        "sms_enabled": settings.sms_enabled,
        "sms_provider": settings.sms_provider if settings.sms_enabled else None,
        "whatsapp_enabled": settings.whatsapp_enabled,
        "whatsapp_provider": settings.whatsapp_provider if settings.whatsapp_enabled else None,
        "send_queue_notification": settings.send_queue_notification,
        "send_reservation_reminder": settings.send_reservation_reminder,
        "reminder_minutes_before": settings.reminder_minutes_before
    }


@frappe.whitelist()
def test_notification(restaurant, mobile_number, channel="sms"):
    """Send a test notification"""
    message = f"This is a test notification from your restaurant POS system."

    if channel == "whatsapp":
        return send_whatsapp(restaurant, mobile_number, message)
    else:
        return send_sms(restaurant, mobile_number, message)
