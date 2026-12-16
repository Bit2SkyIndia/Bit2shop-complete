import frappe
from frappe import _
from frappe.utils import now_datetime, nowdate, getdate, add_days, get_datetime


@frappe.whitelist()
def get_reservations(restaurant=None, date_from=None, date_to=None, status=None):
    """Get reservations with optional filters"""
    filters = {}

    if restaurant:
        filters["restaurant"] = restaurant

    if date_from:
        filters["reservation_date"] = [">=", date_from]
    if date_to:
        if "reservation_date" in filters:
            filters["reservation_date"] = ["between", [date_from, date_to]]
        else:
            filters["reservation_date"] = ["<=", date_to]

    if status:
        if isinstance(status, str):
            filters["status"] = status
        else:
            filters["status"] = ["in", status]
    else:
        # Default to active reservations
        filters["status"] = ["not in", ["Cancelled", "No-Show", "Completed"]]

    reservations = frappe.get_all(
        "Table Reservation",
        filters=filters,
        fields=[
            "name", "customer_name", "mobile_number", "email",
            "party_size", "source", "reservation_date", "reservation_time",
            "duration_minutes", "end_time", "restaurant", "branch",
            "assigned_table", "preferred_room", "status",
            "reminder_sent", "confirmed_at", "notes", "special_requests"
        ],
        order_by="reservation_date asc, reservation_time asc"
    )

    return reservations


@frappe.whitelist()
def get_reservations_for_date(restaurant, date):
    """Get all reservations for a specific date"""
    reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "restaurant": restaurant,
            "reservation_date": date,
            "status": ["not in", ["Cancelled", "No-Show"]]
        },
        fields=[
            "name", "customer_name", "mobile_number", "party_size",
            "reservation_time", "end_time", "assigned_table",
            "status", "special_requests"
        ],
        order_by="reservation_time asc"
    )

    return reservations


@frappe.whitelist()
def create_reservation(
    customer_name,
    party_size,
    reservation_date,
    reservation_time,
    restaurant,
    mobile_number=None,
    email=None,
    duration_minutes=60,
    assigned_table=None,
    preferred_room=None,
    source="Phone",
    notes=None,
    special_requests=None
):
    """Create a new table reservation"""
    if isinstance(party_size, str):
        party_size = int(party_size)
    if isinstance(duration_minutes, str):
        duration_minutes = int(duration_minutes)

    reservation = frappe.new_doc("Table Reservation")
    reservation.customer_name = customer_name
    reservation.party_size = party_size
    reservation.reservation_date = reservation_date
    reservation.reservation_time = reservation_time
    reservation.restaurant = restaurant
    reservation.mobile_number = mobile_number
    reservation.email = email
    reservation.duration_minutes = duration_minutes
    reservation.assigned_table = assigned_table
    reservation.preferred_room = preferred_room
    reservation.source = source
    reservation.notes = notes
    reservation.special_requests = special_requests
    reservation.status = "Pending"

    reservation.insert(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation created for {customer_name} on {reservation_date} at {reservation_time}"
    }


@frappe.whitelist()
def update_reservation(
    reservation_name,
    customer_name=None,
    party_size=None,
    reservation_date=None,
    reservation_time=None,
    duration_minutes=None,
    assigned_table=None,
    status=None,
    notes=None,
    special_requests=None
):
    """Update an existing reservation"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if customer_name:
        reservation.customer_name = customer_name
    if party_size:
        reservation.party_size = int(party_size) if isinstance(party_size, str) else party_size
    if reservation_date:
        reservation.reservation_date = reservation_date
    if reservation_time:
        reservation.reservation_time = reservation_time
    if duration_minutes:
        reservation.duration_minutes = int(duration_minutes) if isinstance(duration_minutes, str) else duration_minutes
    if assigned_table is not None:
        reservation.assigned_table = assigned_table or None
    if status:
        reservation.status = status
    if notes is not None:
        reservation.notes = notes
    if special_requests is not None:
        reservation.special_requests = special_requests

    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation {reservation.name} updated"
    }


@frappe.whitelist()
def confirm_reservation(reservation_name):
    """Confirm a pending reservation and send confirmation notification"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status != "Pending":
        frappe.throw(_("Can only confirm pending reservations"))

    reservation.status = "Confirmed"
    reservation.confirmed_at = now_datetime()
    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    # Send confirmation notification
    notification_result = {"status": "skipped"}
    if reservation.mobile_number:
        try:
            from aidots_hospitality.restaurant_operations.api.notification import notify_reservation_confirmed
            notification_result = notify_reservation_confirmed(reservation_name)
        except Exception as e:
            frappe.log_error(f"Notification error: {str(e)}", "Reservation Notification Error")
            notification_result = {"status": "error", "message": str(e)}

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation for {reservation.customer_name} confirmed",
        "notification": notification_result
    }


@frappe.whitelist()
def cancel_reservation(reservation_name, reason=None):
    """Cancel a reservation and send cancellation notification"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status in ["Seated", "Completed"]:
        frappe.throw(_("Cannot cancel a reservation that is already seated or completed"))

    reservation.status = "Cancelled"
    if reason:
        reservation.notes = f"{reservation.notes or ''}\nCancellation reason: {reason}".strip()
    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    # Send cancellation notification
    notification_result = {"status": "skipped"}
    if reservation.mobile_number:
        try:
            from aidots_hospitality.restaurant_operations.api.notification import notify_reservation_cancelled
            notification_result = notify_reservation_cancelled(reservation_name)
        except Exception as e:
            frappe.log_error(f"Notification error: {str(e)}", "Reservation Notification Error")
            notification_result = {"status": "error", "message": str(e)}

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation for {reservation.customer_name} cancelled",
        "notification": notification_result
    }


@frappe.whitelist()
def mark_arrived(reservation_name):
    """Mark customer as arrived"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status not in ["Pending", "Confirmed"]:
        frappe.throw(_("Invalid status for marking arrival"))

    reservation.status = "Arrived"
    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"{reservation.customer_name} has arrived"
    }


@frappe.whitelist()
def mark_no_show(reservation_name):
    """Mark reservation as no-show"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status in ["Seated", "Completed", "Cancelled"]:
        frappe.throw(_("Invalid status for marking no-show"))

    reservation.status = "No-Show"
    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation for {reservation.customer_name} marked as no-show"
    }


@frappe.whitelist()
def seat_reservation(reservation_name, table_name=None):
    """Seat a reservation - assign table and mark as seated"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status not in ["Confirmed", "Arrived"]:
        frappe.throw(_("Can only seat confirmed or arrived reservations"))

    table = table_name or reservation.assigned_table
    if not table:
        frappe.throw(_("No table assigned. Please assign a table first."))

    # Update reservation
    reservation.status = "Seated"
    reservation.assigned_table = table
    reservation.save(ignore_permissions=True)

    # Update table status
    frappe.db.set_value("Restaurant Table", table, "status", "Reserved")

    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "table": table,
        "message": f"{reservation.customer_name} seated at {table}"
    }


@frappe.whitelist()
def complete_reservation(reservation_name):
    """Mark reservation as completed"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status != "Seated":
        frappe.throw(_("Can only complete seated reservations"))

    reservation.status = "Completed"
    reservation.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "reservation": reservation.name,
        "message": f"Reservation for {reservation.customer_name} completed"
    }


@frappe.whitelist()
def get_available_tables(restaurant, reservation_date, reservation_time, duration_minutes=60, party_size=2):
    """Get available tables for a reservation slot"""
    from aidots_hospitality.restaurant_operations.doctype.table_reservation.table_reservation import (
        get_available_tables_for_reservation
    )

    if isinstance(party_size, str):
        party_size = int(party_size)
    if isinstance(duration_minutes, str):
        duration_minutes = int(duration_minutes)

    tables = get_available_tables_for_reservation(
        restaurant=restaurant,
        reservation_date=reservation_date,
        reservation_time=reservation_time,
        duration_minutes=duration_minutes,
        party_size=party_size
    )

    return tables


@frappe.whitelist()
def get_reservation(reservation_name):
    """Get details of a specific reservation"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    return {
        "name": reservation.name,
        "customer_name": reservation.customer_name,
        "mobile_number": reservation.mobile_number,
        "email": reservation.email,
        "party_size": reservation.party_size,
        "source": reservation.source,
        "reservation_date": str(reservation.reservation_date),
        "reservation_time": str(reservation.reservation_time),
        "duration_minutes": reservation.duration_minutes,
        "end_time": str(reservation.end_time) if reservation.end_time else None,
        "restaurant": reservation.restaurant,
        "branch": reservation.branch,
        "assigned_table": reservation.assigned_table,
        "preferred_room": reservation.preferred_room,
        "status": reservation.status,
        "reminder_sent": reservation.reminder_sent,
        "confirmed_at": str(reservation.confirmed_at) if reservation.confirmed_at else None,
        "notes": reservation.notes,
        "special_requests": reservation.special_requests
    }


@frappe.whitelist()
def get_todays_reservations(restaurant):
    """Get today's reservations for a restaurant"""
    return get_reservations_for_date(restaurant, nowdate())


@frappe.whitelist()
def get_upcoming_reservations(restaurant, days=7):
    """Get upcoming reservations for the next N days"""
    today = nowdate()
    end_date = add_days(today, days)

    return get_reservations(
        restaurant=restaurant,
        date_from=today,
        date_to=end_date
    )


@frappe.whitelist()
def convert_to_queue(reservation_name):
    """Convert arrived reservation to queue entry (if table not ready)"""
    reservation = frappe.get_doc("Table Reservation", reservation_name)

    if reservation.status != "Arrived":
        frappe.throw(_("Can only convert arrived reservations to queue"))

    # Create queue entry
    queue_entry = frappe.new_doc("Queue Entry")
    queue_entry.customer_name = reservation.customer_name
    queue_entry.mobile_number = reservation.mobile_number
    queue_entry.party_size = reservation.party_size
    queue_entry.restaurant = reservation.restaurant
    queue_entry.branch = reservation.branch
    queue_entry.notes = f"From reservation {reservation.name}. {reservation.special_requests or ''}"
    queue_entry.status = "Waiting"
    queue_entry.insert(ignore_permissions=True)

    frappe.db.commit()

    return {
        "status": "success",
        "queue_entry": queue_entry.name,
        "reservation": reservation.name,
        "message": f"Reservation converted to queue entry {queue_entry.name}"
    }


@frappe.whitelist()
def get_reservation_analytics(restaurant, date_from=None, date_to=None):
    """Get reservation analytics for reporting"""
    from frappe.utils import add_days

    # Default to last 30 days
    if not date_from:
        date_from = add_days(nowdate(), -30)
    if not date_to:
        date_to = nowdate()

    # Get all reservations in date range
    reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "restaurant": restaurant,
            "reservation_date": ["between", [date_from, date_to]]
        },
        fields=[
            "name", "status", "party_size", "reservation_date",
            "reservation_time", "source", "created_on"
        ]
    )

    total = len(reservations)
    if total == 0:
        return {
            "total_reservations": 0,
            "by_status": {},
            "by_source": {},
            "by_day_of_week": {},
            "by_hour": {},
            "average_party_size": 0,
            "completion_rate": 0,
            "no_show_rate": 0,
            "cancellation_rate": 0
        }

    # Count by status
    status_counts = {}
    for r in reservations:
        status = r.get("status", "Unknown")
        status_counts[status] = status_counts.get(status, 0) + 1

    # Count by source
    source_counts = {}
    for r in reservations:
        source = r.get("source", "Unknown")
        source_counts[source] = source_counts.get(source, 0) + 1

    # Count by day of week
    day_counts = {
        "Monday": 0, "Tuesday": 0, "Wednesday": 0, "Thursday": 0,
        "Friday": 0, "Saturday": 0, "Sunday": 0
    }
    for r in reservations:
        if r.get("reservation_date"):
            day_name = getdate(r["reservation_date"]).strftime("%A")
            day_counts[day_name] = day_counts.get(day_name, 0) + 1

    # Count by hour
    hour_counts = {}
    for r in reservations:
        if r.get("reservation_time"):
            hour = str(r["reservation_time"])[:2]
            hour_label = f"{hour}:00"
            hour_counts[hour_label] = hour_counts.get(hour_label, 0) + 1

    # Calculate averages and rates
    avg_party_size = sum(r.get("party_size", 0) for r in reservations) / total

    completed = status_counts.get("Completed", 0) + status_counts.get("Seated", 0)
    no_shows = status_counts.get("No-Show", 0)
    cancelled = status_counts.get("Cancelled", 0)

    completion_rate = round((completed / total) * 100, 1) if total > 0 else 0
    no_show_rate = round((no_shows / total) * 100, 1) if total > 0 else 0
    cancellation_rate = round((cancelled / total) * 100, 1) if total > 0 else 0

    return {
        "total_reservations": total,
        "by_status": status_counts,
        "by_source": source_counts,
        "by_day_of_week": day_counts,
        "by_hour": hour_counts,
        "average_party_size": round(avg_party_size, 1),
        "completion_rate": completion_rate,
        "no_show_rate": no_show_rate,
        "cancellation_rate": cancellation_rate,
        "date_range": {
            "from": date_from,
            "to": date_to
        }
    }


@frappe.whitelist()
def get_peak_hours(restaurant, date_from=None, date_to=None):
    """Get peak reservation hours analysis"""
    from frappe.utils import add_days

    if not date_from:
        date_from = add_days(nowdate(), -30)
    if not date_to:
        date_to = nowdate()

    reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "restaurant": restaurant,
            "reservation_date": ["between", [date_from, date_to]],
            "status": ["not in", ["Cancelled"]]
        },
        fields=["reservation_time", "party_size"]
    )

    # Aggregate by hour
    hour_data = {}
    for r in reservations:
        if r.get("reservation_time"):
            hour = int(str(r["reservation_time"])[:2])
            if hour not in hour_data:
                hour_data[hour] = {"count": 0, "total_guests": 0}
            hour_data[hour]["count"] += 1
            hour_data[hour]["total_guests"] += r.get("party_size", 0)

    # Format for chart
    peak_hours = []
    for hour in range(9, 24):  # 9 AM to 11 PM
        data = hour_data.get(hour, {"count": 0, "total_guests": 0})
        peak_hours.append({
            "hour": f"{hour:02d}:00",
            "reservations": data["count"],
            "guests": data["total_guests"]
        })

    # Find peak hour
    max_count = 0
    peak_hour = None
    for h in peak_hours:
        if h["reservations"] > max_count:
            max_count = h["reservations"]
            peak_hour = h["hour"]

    return {
        "hourly_data": peak_hours,
        "peak_hour": peak_hour,
        "peak_hour_count": max_count
    }


@frappe.whitelist()
def get_daily_summary(restaurant, date=None):
    """Get summary for a specific date"""
    if not date:
        date = nowdate()

    reservations = frappe.get_all(
        "Table Reservation",
        filters={
            "restaurant": restaurant,
            "reservation_date": date
        },
        fields=["name", "status", "party_size", "reservation_time", "customer_name"]
    )

    queue_entries = frappe.get_all(
        "Queue Entry",
        filters={
            "restaurant": restaurant,
            "check_in_time": ["like", f"{date}%"]
        },
        fields=["name", "status", "party_size", "check_in_time", "seated_time"]
    )

    # Reservation stats
    total_reservations = len(reservations)
    total_reservation_guests = sum(r.get("party_size", 0) for r in reservations)
    confirmed = len([r for r in reservations if r.get("status") in ["Confirmed", "Arrived", "Seated", "Completed"]])
    pending = len([r for r in reservations if r.get("status") == "Pending"])
    no_shows = len([r for r in reservations if r.get("status") == "No-Show"])

    # Queue stats
    total_queue = len(queue_entries)
    total_queue_guests = sum(q.get("party_size", 0) for q in queue_entries)
    seated_from_queue = len([q for q in queue_entries if q.get("status") == "Seated"])

    # Calculate average wait time for queue
    avg_wait_time = 0
    wait_times = []
    for q in queue_entries:
        if q.get("check_in_time") and q.get("seated_time"):
            wait = (q["seated_time"] - q["check_in_time"]).total_seconds() / 60
            wait_times.append(wait)
    if wait_times:
        avg_wait_time = int(sum(wait_times) / len(wait_times))

    return {
        "date": date,
        "reservations": {
            "total": total_reservations,
            "guests": total_reservation_guests,
            "confirmed": confirmed,
            "pending": pending,
            "no_shows": no_shows
        },
        "queue": {
            "total": total_queue,
            "guests": total_queue_guests,
            "seated": seated_from_queue,
            "average_wait_time": avg_wait_time
        },
        "total_guests": total_reservation_guests + total_queue_guests
    }


@frappe.whitelist()
def get_weekly_trend(restaurant, weeks=4):
    """Get weekly reservation trends"""
    from frappe.utils import add_days, get_first_day_of_week

    trends = []
    today = getdate(nowdate())

    for i in range(weeks):
        week_start = add_days(today, -(i * 7) - today.weekday())
        week_end = add_days(week_start, 6)

        reservations = frappe.get_all(
            "Table Reservation",
            filters={
                "restaurant": restaurant,
                "reservation_date": ["between", [week_start, week_end]]
            },
            fields=["status", "party_size"]
        )

        total = len(reservations)
        guests = sum(r.get("party_size", 0) for r in reservations)
        completed = len([r for r in reservations if r.get("status") in ["Completed", "Seated"]])
        no_shows = len([r for r in reservations if r.get("status") == "No-Show"])

        trends.append({
            "week_start": str(week_start),
            "week_end": str(week_end),
            "week_label": f"Week {weeks - i}",
            "total_reservations": total,
            "total_guests": guests,
            "completed": completed,
            "no_shows": no_shows,
            "completion_rate": round((completed / total) * 100, 1) if total > 0 else 0
        })

    trends.reverse()  # Oldest first
    return trends
