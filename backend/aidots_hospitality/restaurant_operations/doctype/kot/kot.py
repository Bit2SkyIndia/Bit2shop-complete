import frappe
import json
from frappe.model.document import Document
from frappe.utils import now_datetime


class KOT(Document):
    def before_submit(self):
        """Set user info before submit"""
        self.set_user_info()

    def on_submit(self):
        """Actions on submit"""
        self.send_to_kitchen_display()

    def set_user_info(self):
        """Set the user who created this KOT"""
        user_doc = frappe.get_doc("User", self.owner)
        self.user = user_doc.full_name

    def send_to_kitchen_display(self):
        """Send KOT to Kitchen Display System via realtime"""
        if not self.branch or not self.production:
            return

        kot_data = json.loads(frappe.as_json(self))
        channel = f"kot_update_{self.branch}_{self.production}"

        frappe.publish_realtime(
            channel,
            {
                "kot": kot_data,
                "message": "New KOT received"
            }
        )

    @staticmethod
    def update_status(kot_name, status, served_time=None):
        """Update KOT status"""
        kot = frappe.get_doc("KOT", kot_name)
        kot.db_set("order_status", status)

        if status == "Served" and served_time:
            kot.db_set("start_time_serv", served_time)

        frappe.db.commit()
        return kot


# Per-item status order. A whole-ticket action must only ADVANCE a dish, never
# pull one that is already further along backward — e.g. marking the ticket
# "Ready" must NOT reset an already-"Served" dish to "Ready" (that regression
# made the customer's per-dish status jump Served -> Ready).
_ITEM_RANK = {"": 0, "Ready For Prepare": 1, "Preparing": 1, "Ready": 2, "Served": 3}


def _advance_items(kot_name, target):
    """Set every item of the KOT to `target`, skipping any item already ranked
    at or above it (so Served/Ready dishes are never downgraded)."""
    tgt = _ITEM_RANK.get(target, 0)
    for it in frappe.get_all("KOT Item", filters={"parent": kot_name},
                             fields=["name", "custom_item_status"]):
        cur = _ITEM_RANK.get((it.get("custom_item_status") or "").strip(), 0)
        if cur < tgt:
            frappe.db.set_value("KOT Item", it["name"], "custom_item_status",
                                target, update_modified=False)


@frappe.whitelist()
def mark_kot_served(kot_name):
    """Mark KOT as served"""
    served_time = now_datetime().strftime("%H:%M:%S")
    _ensure_item_status_field()
    # Served is the final/highest state → every item advances to it.
    frappe.db.set_value("KOT Item", {"parent": kot_name}, "custom_item_status", "Served", update_modified=False)
    KOT.update_status(kot_name, "Served", served_time)
    return {"status": "success", "message": "KOT marked as served"}


@frappe.whitelist()
def mark_kot_preparing(kot_name):
    """Mark KOT as preparing"""
    _ensure_item_status_field()
    # Only advance not-yet-started items; leave Ready/Served dishes untouched.
    _advance_items(kot_name, "Preparing")
    KOT.update_status(kot_name, "Preparing")
    return {"status": "success", "message": "KOT marked as preparing"}


@frappe.whitelist()
def mark_kot_ready(kot_name):
    """Mark KOT as ready"""
    _ensure_item_status_field()
    # Advance Preparing dishes to Ready, but keep already-Served dishes Served.
    _advance_items(kot_name, "Ready")
    KOT.update_status(kot_name, "Ready")
    return {"status": "success", "message": "KOT marked as ready"}


@frappe.whitelist()
def get_pending_kots(production_unit=None, branch=None):
    """Get list of pending KOTs for kitchen display"""
    filters = {
        "docstatus": 1,
        "order_status": ["in", ["Ready For Prepare", "Preparing", "Ready"]]
    }

    if production_unit:
        filters["production"] = production_unit
    if branch:
        filters["branch"] = branch

    kots = frappe.get_all(
        "KOT",
        filters=filters,
        fields=["name", "invoice", "restaurant_table", "date", "time",
                "order_status", "type", "customer_name", "order_no",
                "comments", "production", "branch", "creation"],
        order_by="time asc"
    )

    # Hide KOTs whose invoice is already paid/closed, so tickets from earlier
    # (paid) rounds do not linger on the kitchen display for reused tables.
    invoice_names = list({k.get("invoice") for k in kots if k.get("invoice")})
    if invoice_names:
        closed = set(frappe.get_all(
            "POS Invoice",
            filters={"name": ["in", invoice_names],
                     "status": ["in", ["Paid", "Consolidated", "Return", "Cancelled"]]},
            pluck="name",
        ))
        if closed:
            # A PREPAID takeaway pays BEFORE the kitchen starts, so a paid ticket
            # that still needs COOKING must stay on the board; only hide paid
            # tickets that are already done (Ready/Served) — the dine-in case.
            _active_cook = {"Ready For Prepare", "Preparing", "Ready"}
            kots = [
                k for k in kots
                if k.get("invoice") not in closed
                or k.get("order_status") in _active_cook
            ]

    # Only show tickets that belong to each table's current order
    # (current_invoice). Tickets left from an earlier order on a reused
    # table are hidden so the kitchen never accumulates stale tickets.
    tables = list({k.get("restaurant_table") for k in kots if k.get("restaurant_table")})
    table_current = {}
    for t in tables:
        table_current[t] = frappe.db.get_value("Restaurant Table", t, "current_invoice")
    def _keep_ticket(k):
        # A ticket stays on the KDS until it is Served / Cancelled (already
        # filtered out above) -- NEVER dropped just because the bill was paid, so
        # a paid order's food is still cooked and handed over. It is hidden only
        # when a DIFFERENT order has since taken its table. This matches the
        # Tables-floor occupancy rule exactly (api/table.get_tables), so the KDS
        # and the floor never disagree and every shown ticket is serveable.
        table = k.get("restaurant_table")
        if not table:
            return True  # takeaway / no table: keep until served
        cur = table_current.get(table)
        return cur is None or cur == k.get("invoice")

    kots = [k for k in kots if _keep_ticket(k)]

    # Scope to the active outlet (branch) via the invoice's custom_restaurant,
    # so one branch's KDS never shows another branch's tickets. None = all.
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        _r = outlet_filter()
    except Exception:
        _r = None
    if _r:
        _inv_branch = {}
        _scoped = []
        for _k in kots:
            _inv = _k.get("invoice")
            # Dine-in / send-to-kitchen tickets are POS Invoices carrying
            # custom_restaurant — scope those to the active outlet as before.
            # A PAID PARCEL is a Sales Invoice with NO reliable outlet tag
            # (its POS profile may map to a differently-named Restaurant than
            # the one the cashier is viewing), so scoping it drops it from the
            # KDS entirely. Always keep parcel tickets on the active KDS.
            if _inv and frappe.db.exists("POS Invoice", _inv):
                _br = _inv_branch.get(_inv)
                if _br is None:
                    _br = frappe.db.get_value("POS Invoice", _inv, "custom_restaurant") or ""
                    _inv_branch[_inv] = _br
                if _br == _r:
                    _scoped.append(_k)
            else:
                _scoped.append(_k)
        kots = _scoped

    # Get items for each KOT, WITH each item's own status for per-item KDS.
    _ensure_item_status_field()
    for kot in kots:
        kot["items"] = frappe.get_all(
            "KOT Item",
            filters={"parent": kot.name},
            fields=["name", "item", "item_name", "quantity", "comments",
                    "cancelled_qty", "custom_item_status"],
        )
        for it in kot["items"]:
            if not it.get("custom_item_status"):
                it["custom_item_status"] = ("Served" if kot.get("order_status") == "Served"
                    else ("Ready" if kot.get("order_status") == "Ready" else "Preparing"))

    return kots


@frappe.whitelist()
def get_served_kots(production_unit=None, branch=None, limit=20):
    """Get list of served KOTs"""
    filters = {
        "docstatus": 1,
        "order_status": "Served"
    }

    if production_unit:
        filters["production"] = production_unit
    if branch:
        filters["branch"] = branch

    return frappe.get_all(
        "KOT",
        filters=filters,
        fields=["name", "invoice", "restaurant_table", "date", "time",
                "order_status", "start_time_serv", "customer_name"],
        order_by="start_time_serv desc",
        limit=limit
    )


# ─── Kitchen alerts (shop-wide) — ready-to-serve + overdue tickets ───────────
# Lightweight signal for the waiters' in-app banner (polled). "ready" = kitchen
# marked it Ready but it isn't served yet (go pick it up). "overdue" = still in
# Ready For Prepare / Preparing longer than `overdue_minutes` (chase it).

@frappe.whitelist()
def get_kitchen_alerts(overdue_minutes=12):
    from frappe.utils import now_datetime, get_datetime, time_diff_in_seconds

    try:
        thresh = int(float(overdue_minutes))
    except Exception:
        thresh = 12

    kots = frappe.get_all(
        "KOT",
        filters={
            "docstatus": 1,
            "order_status": ["in", ["Ready For Prepare", "Preparing", "Ready"]],
        },
        fields=["name", "invoice", "restaurant_table", "date", "time",
                "order_status", "order_no", "customer_name"],
        order_by="time asc",
    )
    if not kots:
        return {"ready": [], "overdue": [], "ready_count": 0,
                "overdue_count": 0, "not_started_count": 0,
                "preparing_count": 0, "threshold": thresh}

    # Drop tickets whose invoice is already paid/closed.
    inv_names = list({k.get("invoice") for k in kots if k.get("invoice")})
    closed = set()
    if inv_names:
        closed = set(frappe.get_all(
            "POS Invoice",
            filters={"name": ["in", inv_names],
                     "status": ["in", ["Paid", "Consolidated", "Return", "Cancelled"]]},
            pluck="name",
        ))

    # Keep only each table's CURRENT order (hide stale tickets from reused tables).
    tables = list({k.get("restaurant_table") for k in kots if k.get("restaurant_table")})
    table_current = {}
    for t in tables:
        table_current[t] = frappe.db.get_value("Restaurant Table", t, "current_invoice")

    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter as _of
        _alert_outlet = _of()
    except Exception:
        _alert_outlet = None
    _alert_branch = {}
    now = now_datetime()
    ready, overdue = [], []
    n_not = 0
    n_prep = 0
    for k in kots:
        if k.get("invoice") in closed:
            continue
        tbl = k.get("restaurant_table")
        if tbl and k.get("invoice") != table_current.get(tbl):
            continue
        if _alert_outlet:
            _inv = k.get("invoice")
            _br = _alert_branch.get(_inv)
            if _br is None:
                _br = frappe.db.get_value("POS Invoice", _inv, "custom_restaurant") or ""
                _alert_branch[_inv] = _br
            if _br != _alert_outlet:
                continue

        _st = k.get("order_status")
        if _st == "Ready For Prepare":
            n_not += 1
        elif _st == "Preparing":
            n_prep += 1

        mins = 0
        try:
            dt = get_datetime("%s %s" % (k.get("date"), k.get("time")))
            mins = int(time_diff_in_seconds(now, dt) // 60)
        except Exception:
            mins = 0

        entry = {
            "kot": k.get("name"),
            "table": tbl or "",
            "order_no": k.get("order_no") or "",
            "customer": k.get("customer_name") or "",
            "minutes": max(mins, 0),
            "status": k.get("order_status") or "",
        }
        if k.get("order_status") == "Ready":
            ready.append(entry)
        elif mins >= thresh:
            overdue.append(entry)

    overdue.sort(key=lambda x: x["minutes"], reverse=True)
    return {
        "ready": ready,
        "overdue": overdue,
        "ready_count": len(ready),
        "overdue_count": len(overdue),
        "not_started_count": n_not,
        "preparing_count": n_prep,
        "threshold": thresh,
    }


@frappe.whitelist()
def get_production_units(branch=None):
    """List Production Units (kitchen stations) for the device's station
    picker. Scoped to the active outlet (branch) when one is set, else all."""
    if not branch:
        try:
            from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
            branch = outlet_filter()
        except Exception:
            branch = None
    filters = {"branch": branch} if branch else {}
    units = frappe.get_all(
        "Production Unit", filters=filters,
        fields=["name", "production_name", "branch"], order_by="name asc"
    )
    if not units:
        units = frappe.get_all(
            "Production Unit",
            fields=["name", "production_name", "branch"], order_by="name asc"
        )
    return units


def _ensure_item_status_field():
    """Lazily add the per-item status field to KOT Item (app is shared across all
    restaurant sites, so self-heal like the other custom fields). Idempotent."""
    if frappe.db.has_column("KOT Item", "custom_item_status"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_field
        prev = frappe.session.user
        frappe.set_user("Administrator")
        try:
            create_custom_field("KOT Item", {
                "fieldname": "custom_item_status",
                "label": "Item Status",
                "fieldtype": "Select",
                "options": "Preparing\nReady\nServed",
                "default": "Preparing",
                "insert_after": "comments",
            })
            frappe.db.commit()
        finally:
            frappe.set_user(prev)
    except Exception:
        frappe.db.rollback()


def _derive_kot_status(kot_name):
    """Recompute the parent KOT.order_status from its items' statuses so every
    existing consumer (KDS columns, table occupancy, get_pending_kots filters)
    keeps working unchanged:
      all Served            -> Served
      all Ready/Served      -> Ready
      some advanced + some Preparing -> Preparing
      nothing advanced yet  -> leave as-is (keeps a brand-new ticket in Pending)."""
    raw = frappe.get_all(
        "KOT Item", filters={"parent": kot_name}, pluck="custom_item_status")
    if not raw:
        return
    # NULL/unset item = not started yet (Pending). Do NOT default it to
    # "Preparing" (that conflated untouched items with in-progress ones).
    statuses = [s or "Pending" for s in raw]
    current = frappe.db.get_value("KOT", kot_name, "order_status")
    if all(s == "Served" for s in statuses):
        new = "Served"
    elif all(s in ("Ready", "Served") for s in statuses):
        new = "Ready"
    elif any(s in ("Preparing", "Ready", "Served") for s in statuses):
        # ANY item advanced past Pending (incl. Preparing) moves the whole
        # KOT into the Preparing column. Previously only Ready/Served did, so
        # a ticket whose items were all "Preparing" stayed stuck in Pending.
        new = "Preparing"
    else:
        new = current  # nothing started yet -> stay Pending
    if new and new != current:
        served_time = now_datetime().strftime("%H:%M:%S") if new == "Served" else None
        KOT.update_status(kot_name, new, served_time)


@frappe.whitelist()
def update_kot_item_status(kot_name, item_name, status):
    """Set ONE KOT item's status (Preparing/Ready/Served) then recompute the
    parent KOT status. item_name = the KOT Item child row docname (returned by
    get_pending_kots)."""
    if status not in ("Preparing", "Ready", "Served"):
        frappe.throw("Invalid status")
    _ensure_item_status_field()
    if frappe.db.get_value("KOT Item", item_name, "parent") != kot_name:
        frappe.throw("Item does not belong to this KOT")
    frappe.db.set_value("KOT Item", item_name, "custom_item_status", status, update_modified=False)
    _derive_kot_status(kot_name)
    frappe.db.commit()
    return {"status": "success"}
