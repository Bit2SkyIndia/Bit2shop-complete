import frappe

no_cache = 1

def get_context(context):
    context.no_header = 1
    context.no_sidebar = 1
    context.no_navbar = 1

    entry_id = frappe.form_dict.get("id")
    if not entry_id:
        context.error = "No queue entry specified"
        context.error_detail = "Please use the link provided in your notification."
        return

    if not frappe.db.exists("Queue Entry", entry_id):
        context.error = "Queue entry not found"
        context.error_detail = "This queue entry may have expired or been removed."
        return

    entry = frappe.db.get_value("Queue Entry", entry_id,
        ["name", "customer_name", "party_size", "queue_position",
         "estimated_wait_time", "status", "check_in_time",
         "restaurant", "assigned_table"], as_dict=True)

    # Calculate waited minutes
    waited_minutes = 0
    if entry.check_in_time:
        from frappe.utils import time_diff_in_seconds, now_datetime
        waited_minutes = int(time_diff_in_seconds(now_datetime(), entry.check_in_time) / 60)

    # Count people ahead
    people_ahead = 0
    if entry.status in ("Waiting", "Notified"):
        people_ahead = frappe.db.count("Queue Entry", {
            "restaurant": entry.restaurant,
            "status": "Waiting",
            "queue_position": ["<", entry.queue_position]
        })

    context.entry = entry
    context.entry_id = entry_id
    context.restaurant_name = entry.restaurant
    context.waited_minutes = waited_minutes
    context.people_ahead = people_ahead
