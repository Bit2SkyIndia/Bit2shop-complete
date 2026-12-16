import frappe
from frappe.utils import nowdate, nowtime, add_to_date, get_datetime, now_datetime


def send_reservation_reminders():
    """
    Scheduled task to send reservation reminders.
    Runs every 5 minutes and checks for reservations that need reminders.
    """
    # Get all restaurants with notification settings
    notification_settings = frappe.get_all(
        "Restaurant Notification Settings",
        filters={
            "send_reservation_reminder": 1
        },
        fields=["restaurant", "reminder_minutes_before", "sms_enabled", "whatsapp_enabled"]
    )

    for settings in notification_settings:
        if not settings.sms_enabled and not settings.whatsapp_enabled:
            continue

        try:
            send_reminders_for_restaurant(
                settings.restaurant,
                settings.reminder_minutes_before or 60
            )
        except Exception as e:
            frappe.log_error(
                f"Error sending reminders for {settings.restaurant}: {str(e)}",
                "Reservation Reminder Task Error"
            )


def send_reminders_for_restaurant(restaurant, reminder_minutes_before):
    """Send reminders for a specific restaurant"""
    from aidots_hospitality.restaurant_operations.api.notification import notify_reservation_reminder

    now = now_datetime()
    today = nowdate()

    # Calculate the time window for reminders
    # We want to send reminders for reservations that are:
    # - Today
    # - Within the reminder window (e.g., 60 minutes from now)
    # - Haven't received a reminder yet
    # - Status is Pending or Confirmed

    # Time window: current time + reminder_minutes_before
    reminder_window_start = now
    reminder_window_end = add_to_date(now, minutes=reminder_minutes_before + 5)  # +5 min buffer

    # Get reservations that need reminders
    reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "restaurant": restaurant,
            "reservation_date": today,
            "status": ["in", ["Pending", "Confirmed"]],
            "reminder_sent": 0,
            "mobile_number": ["is", "set"]
        },
        fields=["name", "reservation_time", "customer_name"]
    )

    for reservation in reservations:
        try:
            # Calculate the exact datetime of the reservation
            reservation_datetime = get_datetime(f"{today} {reservation.reservation_time}")

            # Calculate when the reminder should be sent
            reminder_time = add_to_date(reservation_datetime, minutes=-reminder_minutes_before)

            # Check if it's time to send the reminder
            # (current time is within 5 minutes of the reminder time)
            if reminder_time <= now <= add_to_date(reminder_time, minutes=5):
                frappe.log_error(
                    f"Sending reminder for {reservation.customer_name} at {reservation.reservation_time}",
                    "Reservation Reminder Debug"
                )
                notify_reservation_reminder(reservation.name)

        except Exception as e:
            frappe.log_error(
                f"Error sending reminder for {reservation.name}: {str(e)}",
                "Reservation Reminder Error"
            )


def send_queue_reminders():
    """
    Scheduled task to send queue reminders.
    Runs every 5 minutes and notifies customers whose turn is approaching.
    Logic: If estimated_wait_time - time_already_waited <= queue_reminder_minutes_before,
    send a "your turn is coming" notification.
    """
    notification_settings = frappe.get_all(
        "Restaurant Notification Settings",
        filters={
            "send_queue_reminder": 1
        },
        fields=["restaurant", "queue_reminder_minutes_before", "queue_reminder_template",
                "sms_enabled", "whatsapp_enabled"]
    )

    for settings in notification_settings:
        if not settings.sms_enabled and not settings.whatsapp_enabled:
            continue

        try:
            send_queue_reminders_for_restaurant(
                settings.restaurant,
                settings.queue_reminder_minutes_before or 15,
                settings.queue_reminder_template
            )
        except Exception as e:
            frappe.log_error(
                f"Error sending queue reminders for {settings.restaurant}: {str(e)}",
                "Queue Reminder Task Error"
            )


def send_queue_reminders_for_restaurant(restaurant, reminder_minutes_before, template=None):
    """Send queue reminders for a specific restaurant"""
    from aidots_hospitality.restaurant_operations.api.notification import send_whatsapp, send_sms

    now = now_datetime()

    # Get waiting queue entries that haven't been reminded yet
    entries = frappe.get_all(
        "Queue Entry",
        filters={
            "restaurant": restaurant,
            "status": "Waiting",
            "queue_reminder_sent": 0,
        },
        fields=["name", "customer_name", "mobile_number", "email",
                "party_size", "queue_position", "estimated_wait_time",
                "check_in_time"]
    )

    settings = frappe.get_doc("Restaurant Notification Settings", restaurant)

    for entry in entries:
        try:
            if not entry.check_in_time or not entry.estimated_wait_time:
                continue

            # Calculate how many minutes the customer has already waited
            waited_seconds = (now - get_datetime(entry.check_in_time)).total_seconds()
            waited_minutes = waited_seconds / 60

            # Calculate remaining wait time
            remaining_minutes = entry.estimated_wait_time - waited_minutes

            # Send reminder if remaining time is within the reminder window
            # and remaining time is still positive (they haven't passed their time)
            if 0 < remaining_minutes <= reminder_minutes_before:
                remaining_int = max(1, int(remaining_minutes))

                # Build message from template
                message = (template or
                    "Hi {customer_name}! Your table at {restaurant_name} will be ready "
                    "in approximately {wait_time} minutes. Please be ready! "
                    "Position: #{queue_position}"
                ).format(
                    customer_name=entry.customer_name or "Guest",
                    restaurant_name=restaurant,
                    wait_time=remaining_int,
                    queue_position=entry.queue_position or "",
                    party_size=entry.party_size or "",
                    table_name=""
                )

                notification_sent = False

                # Send via WhatsApp
                if settings.whatsapp_enabled and entry.mobile_number:
                    try:
                        send_whatsapp(restaurant, entry.mobile_number, message)
                        notification_sent = True
                    except Exception as e:
                        frappe.log_error(
                            f"WhatsApp queue reminder error for {entry.name}: {str(e)}",
                            "Queue Reminder WhatsApp Error"
                        )

                # Send via SMS
                if settings.sms_enabled and entry.mobile_number and not notification_sent:
                    try:
                        send_sms(restaurant, entry.mobile_number, message)
                        notification_sent = True
                    except Exception as e:
                        frappe.log_error(
                            f"SMS queue reminder error for {entry.name}: {str(e)}",
                            "Queue Reminder SMS Error"
                        )

                # Mark as reminded
                if notification_sent:
                    frappe.db.set_value("Queue Entry", entry.name, "queue_reminder_sent", 1)

        except Exception as e:
            frappe.log_error(
                f"Error processing queue reminder for {entry.name}: {str(e)}",
                "Queue Reminder Error"
            )

    frappe.db.commit()


def cleanup_old_queue_entries():
    """
    Optional: Clean up old queue entries (can be scheduled daily).
    Removes queue entries older than 7 days that are completed/cancelled.
    """
    from frappe.utils import add_days

    cutoff_date = add_days(nowdate(), -7)

    old_entries = frappe.get_all(
        "Queue Entry",
        filters={
            "status": ["in", ["Seated", "Cancelled", "No-Show"]],
            "creation": ["<", cutoff_date]
        },
        fields=["name"]
    )

    for entry in old_entries:
        try:
            frappe.delete_doc("Queue Entry", entry.name, force=True)
        except Exception:
            pass

    if old_entries:
        frappe.db.commit()


def cleanup_old_reservations():
    """
    Optional: Archive old completed reservations (can be scheduled daily).
    """
    from frappe.utils import add_days

    cutoff_date = add_days(nowdate(), -30)

    # Just mark them, don't delete - for analytics purposes
    old_reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "status": ["in", ["Completed", "Cancelled", "No-Show"]],
            "reservation_date": ["<", cutoff_date]
        },
        fields=["name"]
    )

    # Could archive to a separate table or add an "archived" flag
    # For now, we just log the count
    if old_reservations:
        frappe.log_error(
            f"Found {len(old_reservations)} old reservations that could be archived",
            "Reservation Cleanup Info"
        )
