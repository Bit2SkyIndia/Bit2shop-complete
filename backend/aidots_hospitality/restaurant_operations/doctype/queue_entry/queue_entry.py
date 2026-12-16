# Copyright (c) 2025, AI Dots and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class QueueEntry(Document):
    def before_insert(self):
        """Set check-in time and calculate queue position"""
        self.check_in_time = now_datetime()
        self.calculate_queue_position()
        # Only auto-calculate if not manually set
        if not self.estimated_wait_time:
            self.calculate_estimated_wait_time()

    def validate(self):
        """Validate queue entry"""
        self.validate_party_size()

    def validate_party_size(self):
        """Ensure party size is positive"""
        if self.party_size and self.party_size < 1:
            frappe.throw(_("Party size must be at least 1"))

    def calculate_queue_position(self):
        """Calculate position in queue based on existing waiting entries"""
        waiting_count = frappe.db.count(
            "Queue Entry",
            filters={
                "restaurant": self.restaurant,
                "status": "Waiting",
                "name": ["!=", self.name or ""]
            }
        )
        self.queue_position = waiting_count + 1

    def calculate_estimated_wait_time(self):
        """Calculate estimated wait time based on average turnover and queue position"""
        # Get average table turnover time (default 45 minutes)
        avg_turnover = 45

        # Get number of tables that can accommodate this party size
        available_tables = frappe.db.count(
            "Restaurant Table",
            filters={
                "restaurant": self.restaurant,
                "no_of_seats": [">=", self.party_size],
                "status": ["in", ["Available", "Occupied"]]
            }
        )

        if available_tables > 0:
            # Estimate: (position / available_tables) * avg_turnover
            self.estimated_wait_time = int(
                (self.queue_position / available_tables) * avg_turnover
            )
        else:
            self.estimated_wait_time = self.queue_position * avg_turnover

    def on_update(self):
        """Handle status changes"""
        if self.status == "Seated" and not self.seated_time:
            self.db_set("seated_time", now_datetime())
            # Recalculate positions for remaining entries
            self.recalculate_queue_positions()

        if self.status in ["Cancelled", "No-Show"]:
            self.recalculate_queue_positions()

    def recalculate_queue_positions(self):
        """Recalculate positions for all waiting entries"""
        waiting_entries = frappe.get_all(
            "Queue Entry",
            filters={
                "restaurant": self.restaurant,
                "status": "Waiting"
            },
            fields=["name"],
            order_by="check_in_time asc"
        )

        for idx, entry in enumerate(waiting_entries, start=1):
            if entry.name != self.name:
                frappe.db.set_value("Queue Entry", entry.name, "queue_position", idx)

        frappe.db.commit()
