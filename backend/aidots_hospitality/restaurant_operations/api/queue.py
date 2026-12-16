import frappe
from frappe import _
from frappe.utils import now_datetime, nowdate, nowtime


@frappe.whitelist()
def get_queue(restaurant=None, branch=None, status=None):
    """Get current queue entries with optional filters"""
    filters = {}

    if restaurant:
        filters["restaurant"] = restaurant
    if branch:
        filters["branch"] = branch
    if status:
        filters["status"] = status
    else:
        # Default to showing active queue entries
        filters["status"] = ["in", ["Waiting", "Notified"]]

    entries = frappe.get_all(
        "Queue Entry",
        filters=filters,
        fields=[
            "name", "customer_name", "mobile_number", "email", "party_size",
            "queue_position", "estimated_wait_time", "status",
            "check_in_time", "seated_time", "assigned_table",
            "restaurant", "branch", "notes"
        ],
        order_by="queue_position asc"
    )

    # Calculate queue stats
    waiting_count = len([e for e in entries if e.get("status") == "Waiting"])
    avg_wait = 0
    if waiting_count > 0:
        total_wait = sum(e.get("estimated_wait_time", 0) for e in entries if e.get("status") == "Waiting")
        avg_wait = total_wait // waiting_count

    return {
        "entries": entries,
        "stats": {
            "waiting_count": waiting_count,
            "average_wait_time": avg_wait
        }
    }


@frappe.whitelist()
def add_to_queue(
    customer_name,
    party_size,
    restaurant,
    mobile_number=None,
    email=None,
    notes=None,
    estimated_wait_time=None
):
    """Add a new customer to the waiting queue"""
    import json

    if isinstance(party_size, str):
        party_size = int(party_size)

    entry = frappe.new_doc("Queue Entry")
    entry.customer_name = customer_name
    entry.party_size = party_size
    entry.restaurant = restaurant
    entry.mobile_number = mobile_number
    entry.email = email
    entry.notes = notes
    entry.status = "Waiting"

    # Set manual wait time if provided; otherwise before_insert will auto-calculate
    if estimated_wait_time:
        entry.estimated_wait_time = int(estimated_wait_time)

    entry.insert(ignore_permissions=True)
    frappe.db.commit()

    # Use host_name from site config (avoids :8000 appended by get_url with reverse proxies)
    base_url = frappe.get_site_config().get("host_name") or frappe.utils.get_url()
    status_url = f"{base_url}/queue-status?id={entry.name}"

    # Send confirmation email with tracking link
    if email:
        try:
            from aidots_hospitality.restaurant_operations.api.notification import send_email_notification
            wait_text = f" Estimated wait: ~{entry.estimated_wait_time} minutes." if entry.estimated_wait_time else ""
            send_email_notification(
                recipient=email,
                subject=f"You're in the queue - {restaurant}",
                message=f"Hi {customer_name}! You've been added to the queue at {restaurant}. "
                        f"Your position is #{entry.queue_position}.{wait_text} "
                        f"We'll notify you when your table is ready.",
                restaurant_name=restaurant,
                queue_status_url=status_url
            )
        except Exception:
            pass  # Don't fail the queue add if email fails

    return {
        "status": "success",
        "entry": entry.name,
        "queue_position": entry.queue_position,
        "estimated_wait_time": entry.estimated_wait_time,
        "status_url": status_url,
        "message": f"{customer_name} added to queue at position {entry.queue_position}"
    }


@frappe.whitelist()
def update_queue_entry(entry_name, status=None, notes=None, assigned_table=None):
    """Update a queue entry's status or details"""
    entry = frappe.get_doc("Queue Entry", entry_name)

    if status:
        entry.status = status
    if notes is not None:
        entry.notes = notes
    if assigned_table:
        entry.assigned_table = assigned_table

    entry.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "entry": entry.name,
        "message": f"Queue entry {entry.name} updated"
    }


@frappe.whitelist()
def notify_customer(entry_name, table_name=None, message=None):
    """Mark customer as notified (table is ready) and send notification"""
    entry = frappe.get_doc("Queue Entry", entry_name)

    if entry.status != "Waiting":
        frappe.throw(_("Can only notify waiting customers"))

    entry.status = "Notified"
    if table_name:
        entry.assigned_table = table_name
    entry.save(ignore_permissions=True)
    frappe.db.commit()

    # Send notification (SMS/WhatsApp/Email)
    notification_result = {"status": "skipped"}
    if entry.mobile_number or entry.email:
        try:
            from aidots_hospitality.restaurant_operations.api.notification import notify_queue_ready
            notification_result = notify_queue_ready(entry.name, table_name)
        except Exception as e:
            frappe.log_error(f"Notification error: {str(e)}", "Queue Notification Error")
            notification_result = {"status": "error", "message": str(e)}

    return {
        "status": "success",
        "entry": entry.name,
        "message": f"Customer {entry.customer_name} has been notified",
        "notification": notification_result
    }


@frappe.whitelist()
def seat_customer(entry_name, table_name, create_order=False, pos_profile=None, customer=None):
    """Seat a customer from the queue and optionally create an order"""
    import json

    entry = frappe.get_doc("Queue Entry", entry_name)

    if entry.status not in ["Waiting", "Notified"]:
        frappe.throw(_("Customer has already been seated or removed from queue"))

    # Update queue entry
    entry.status = "Seated"
    entry.assigned_table = table_name
    entry.seated_time = now_datetime()
    entry.save(ignore_permissions=True)

    # Update table status
    frappe.db.set_value(
        "Restaurant Table",
        table_name,
        {"status": "Occupied"}
    )

    result = {
        "status": "success",
        "entry": entry.name,
        "table": table_name,
        "message": f"{entry.customer_name} seated at {table_name}"
    }

    # Optionally create a POS order
    if create_order and pos_profile:
        customer_name = customer or "Walk In Customer"

        # Create POS Invoice
        invoice = frappe.new_doc("POS Invoice")
        invoice.customer = customer_name
        invoice.pos_profile = pos_profile

        pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)
        invoice.company = pos_profile_doc.company
        invoice.selling_price_list = pos_profile_doc.selling_price_list

        invoice.posting_date = nowdate()
        invoice.posting_time = nowtime()
        invoice.custom_restaurant_table = table_name
        invoice.custom_restaurant = entry.restaurant
        invoice.custom_no_of_pax = entry.party_size

        invoice.insert(ignore_permissions=True)

        # Update table with invoice
        frappe.db.set_value(
            "Restaurant Table",
            table_name,
            {"current_invoice": invoice.name}
        )

        # Link invoice to queue entry
        entry.db_set("assigned_invoice", invoice.name)

        result["invoice"] = invoice.name

    frappe.db.commit()

    return result


@frappe.whitelist()
def remove_from_queue(entry_name, reason="Cancelled"):
    """Remove a customer from the queue"""
    entry = frappe.get_doc("Queue Entry", entry_name)

    if entry.status in ["Seated"]:
        frappe.throw(_("Cannot remove a seated customer from queue"))

    entry.status = reason  # Cancelled or No-Show
    entry.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "entry": entry.name,
        "message": f"{entry.customer_name} removed from queue ({reason})"
    }


@frappe.whitelist()
def get_queue_entry(entry_name):
    """Get details of a specific queue entry"""
    entry = frappe.get_doc("Queue Entry", entry_name)

    return {
        "name": entry.name,
        "customer_name": entry.customer_name,
        "mobile_number": entry.mobile_number,
        "party_size": entry.party_size,
        "queue_position": entry.queue_position,
        "estimated_wait_time": entry.estimated_wait_time,
        "status": entry.status,
        "check_in_time": str(entry.check_in_time) if entry.check_in_time else None,
        "seated_time": str(entry.seated_time) if entry.seated_time else None,
        "assigned_table": entry.assigned_table,
        "assigned_invoice": entry.assigned_invoice,
        "restaurant": entry.restaurant,
        "branch": entry.branch,
        "notes": entry.notes
    }


@frappe.whitelist()
def get_suggested_tables(entry_name):
    """Get suggested tables for a queue entry based on party size"""
    entry = frappe.get_doc("Queue Entry", entry_name)

    tables = frappe.get_all(
        "Restaurant Table",
        filters={
            "restaurant": entry.restaurant,
            "status": "Available",
            "no_of_seats": [">=", entry.party_size],
            "is_take_away": 0
        },
        fields=["name", "no_of_seats", "restaurant_room", "minimum_seating"],
        order_by="no_of_seats asc"
    )

    return {
        "entry": entry.name,
        "party_size": entry.party_size,
        "suggested_tables": tables
    }


@frappe.whitelist()
def get_queue_analytics(restaurant=None, branch=None, date_from=None, date_to=None):
    """Get queue analytics for reporting"""
    from frappe.utils import getdate, add_days

    filters = {}

    if restaurant:
        filters["restaurant"] = restaurant
    if branch:
        filters["branch"] = branch

    # Default to last 7 days
    if not date_from:
        date_from = add_days(nowdate(), -7)
    if not date_to:
        date_to = nowdate()

    # Get all entries in date range
    entries = frappe.get_all(
        "Queue Entry",
        filters={
            **filters,
            "check_in_time": [">=", date_from],
            "check_in_time": ["<=", date_to]
        },
        fields=[
            "name", "status", "party_size", "check_in_time",
            "seated_time", "estimated_wait_time"
        ]
    )

    # Calculate stats
    total_entries = len(entries)
    seated_entries = [e for e in entries if e.get("status") == "Seated"]
    cancelled_entries = [e for e in entries if e.get("status") == "Cancelled"]
    noshow_entries = [e for e in entries if e.get("status") == "No-Show"]

    # Calculate average actual wait time
    avg_actual_wait = 0
    if seated_entries:
        total_wait = 0
        count = 0
        for entry in seated_entries:
            if entry.get("check_in_time") and entry.get("seated_time"):
                wait_time = (entry["seated_time"] - entry["check_in_time"]).total_seconds() / 60
                total_wait += wait_time
                count += 1
        if count > 0:
            avg_actual_wait = int(total_wait / count)

    # Calculate average party size
    avg_party_size = 0
    if total_entries > 0:
        avg_party_size = sum(e.get("party_size", 0) for e in entries) / total_entries

    return {
        "total_entries": total_entries,
        "seated_count": len(seated_entries),
        "cancelled_count": len(cancelled_entries),
        "noshow_count": len(noshow_entries),
        "noshow_rate": round(len(noshow_entries) / total_entries * 100, 1) if total_entries > 0 else 0,
        "average_wait_time": avg_actual_wait,
        "average_party_size": round(avg_party_size, 1)
    }


@frappe.whitelist(allow_guest=True)
def get_public_queue_status(entry_id):
    """Public endpoint for customers to check their queue position (no auth required)"""
    if not entry_id or not frappe.db.exists("Queue Entry", entry_id):
        return {"error": "not_found"}

    entry = frappe.db.get_value("Queue Entry", entry_id,
        ["name", "customer_name", "party_size", "queue_position",
         "estimated_wait_time", "status", "check_in_time",
         "restaurant", "assigned_table"], as_dict=True)

    # Calculate live wait time from check_in_time
    waited_minutes = 0
    if entry.check_in_time:
        from frappe.utils import time_diff_in_seconds
        waited_minutes = int(time_diff_in_seconds(now_datetime(), entry.check_in_time) / 60)

    # Count people ahead
    people_ahead = 0
    if entry.status in ("Waiting", "Notified"):
        people_ahead = frappe.db.count("Queue Entry", {
            "restaurant": entry.restaurant,
            "status": "Waiting",
            "queue_position": ["<", entry.queue_position]
        })

    return {
        "name": entry.name,
        "customer_name": entry.customer_name,
        "party_size": entry.party_size,
        "queue_position": entry.queue_position,
        "estimated_wait_time": entry.estimated_wait_time,
        "status": entry.status,
        "waited_minutes": waited_minutes,
        "people_ahead": people_ahead,
        "restaurant": entry.restaurant,
        "assigned_table": entry.assigned_table
    }
