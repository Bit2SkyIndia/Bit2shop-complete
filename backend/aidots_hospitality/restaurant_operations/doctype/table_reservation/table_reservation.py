import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime, get_datetime, add_to_date, getdate, get_time, time_diff_in_seconds


class TableReservation(Document):
    def validate(self):
        self.validate_reservation_time()
        self.calculate_end_time()
        self.check_table_availability()

    def validate_reservation_time(self):
        """Ensure reservation is not in the past"""
        from frappe.utils import getdate, nowdate

        if not self.is_new():
            return  # Skip validation for existing reservations

        today = getdate(nowdate())
        reservation_date = getdate(self.reservation_date)

        # If date is in the past, reject
        if reservation_date < today:
            frappe.throw(_("Reservation date cannot be in the past"))

        # If date is today, check if time has passed
        if reservation_date == today:
            from frappe.utils import nowtime
            current_time = nowtime()  # Returns HH:MM:SS format

            # Compare times (both in HH:MM:SS format)
            if str(self.reservation_time) < current_time:
                frappe.throw(_("Reservation time has already passed. Please select a future time."))

    def calculate_end_time(self):
        """Calculate end time based on duration"""
        if self.reservation_time and self.duration_minutes:
            from datetime import datetime, timedelta
            start_time = datetime.strptime(str(self.reservation_time), "%H:%M:%S")
            end_time = start_time + timedelta(minutes=self.duration_minutes)
            self.end_time = end_time.strftime("%H:%M:%S")

    def check_table_availability(self):
        """Check if assigned table is available for the reservation time"""
        if not self.assigned_table:
            return

        # Check for overlapping reservations on the same table
        overlapping = frappe.db.sql("""
            SELECT name, customer_name, reservation_time, end_time
            FROM `tabTable Reservation`
            WHERE assigned_table = %s
            AND reservation_date = %s
            AND status NOT IN ('Cancelled', 'No-Show', 'Completed')
            AND name != %s
            AND (
                (reservation_time <= %s AND end_time > %s)
                OR (reservation_time < %s AND end_time >= %s)
                OR (reservation_time >= %s AND end_time <= %s)
            )
        """, (
            self.assigned_table,
            self.reservation_date,
            self.name or "",
            self.reservation_time, self.reservation_time,
            self.end_time, self.end_time,
            self.reservation_time, self.end_time
        ), as_dict=True)

        if overlapping:
            frappe.throw(
                _("Table {0} is already reserved by {1} from {2} to {3}").format(
                    self.assigned_table,
                    overlapping[0].customer_name,
                    overlapping[0].reservation_time,
                    overlapping[0].end_time
                )
            )

    def on_update(self):
        """Handle status changes"""
        if self.has_value_changed("status"):
            if self.status == "Confirmed" and not self.confirmed_at:
                self.db_set("confirmed_at", now_datetime())

            # When customer arrives, optionally add to queue
            if self.status == "Arrived":
                self.handle_arrival()

    def handle_arrival(self):
        """Handle customer arrival - can add to queue if table not ready"""
        if self.assigned_table:
            table = frappe.get_doc("Restaurant Table", self.assigned_table)
            if table.status == "Available":
                # Table is ready, can seat directly
                pass
            else:
                # Table not ready, could add to queue
                pass


def get_available_tables_for_reservation(restaurant, reservation_date, reservation_time, duration_minutes, party_size):
    """Get tables available for a specific reservation slot"""
    from datetime import datetime, timedelta

    start_time = datetime.strptime(str(reservation_time), "%H:%M:%S")
    end_time = start_time + timedelta(minutes=duration_minutes)
    end_time_str = end_time.strftime("%H:%M:%S")

    # Get all tables that can accommodate the party
    all_tables = frappe.get_all(
        "Restaurant Table",
        filters={
            "restaurant": restaurant,
            "no_of_seats": [">=", party_size],
            "is_take_away": 0
        },
        fields=["name", "no_of_seats", "restaurant_room", "minimum_seating"]
    )

    # Get tables with overlapping reservations
    reserved_tables = frappe.db.sql("""
        SELECT DISTINCT assigned_table
        FROM `tabTable Reservation`
        WHERE restaurant = %s
        AND reservation_date = %s
        AND status NOT IN ('Cancelled', 'No-Show', 'Completed')
        AND assigned_table IS NOT NULL
        AND (
            (reservation_time <= %s AND end_time > %s)
            OR (reservation_time < %s AND end_time >= %s)
            OR (reservation_time >= %s AND end_time <= %s)
        )
    """, (
        restaurant,
        reservation_date,
        reservation_time, reservation_time,
        end_time_str, end_time_str,
        reservation_time, end_time_str
    ), as_list=True)

    reserved_table_names = [t[0] for t in reserved_tables]

    # Filter out reserved tables
    available_tables = [t for t in all_tables if t.name not in reserved_table_names]

    return available_tables
