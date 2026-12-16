# In-app Kitchen (Production Unit) manager. Lets a shop owner create kitchens
# and assign categories (item groups) to each, so orders auto-split across
# kitchens. Isolated, additive module — does not change any existing KOT logic.
import json

import frappe
from frappe import _


def _active_branch(branch=None):
    if branch:
        return branch
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


def _default_restaurant_branch():
    """restaurant + branch for a NEW Production Unit, copied from an existing
    one (every shop is seeded with a default kitchen); else the first
    Restaurant record. Production Unit requires `restaurant`."""
    existing = frappe.get_all(
        "Production Unit", fields=["restaurant", "branch"], limit=1
    )
    if existing:
        return existing[0].get("restaurant"), existing[0].get("branch")
    rest = frappe.get_all("Restaurant", fields=["name"], limit=1)
    return (rest[0]["name"] if rest else None), None


def _groups_of(unit_name):
    rows = frappe.get_all(
        "Production Item Groups",
        filters={"parent": unit_name, "parenttype": "Production Unit"},
        fields=["item_group"],
        order_by="idx asc",
    )
    return [r["item_group"] for r in rows if r.get("item_group")]


@frappe.whitelist()
def get_kitchens(branch=None):
    """List kitchens (Production Units) with their assigned categories."""
    branch = _active_branch(branch)
    filters = {"branch": branch} if branch else {}
    units = frappe.get_all(
        "Production Unit", filters=filters,
        fields=["name", "production_name"], order_by="creation asc",
    )
    if not units and branch:
        units = frappe.get_all(
            "Production Unit",
            fields=["name", "production_name"], order_by="creation asc",
        )
    return [
        {
            "name": u["name"],
            "production_name": u.get("production_name") or u["name"],
            "item_groups": _groups_of(u["name"]),
        }
        for u in units
    ]


@frappe.whitelist()
def save_kitchen(production_name, item_groups=None, name=None, branch=None):
    """Create or update a kitchen and its categories. A category belongs to
    exactly ONE kitchen — it is removed from any other kitchen so an item never
    routes to two kitchens (no duplicate tickets). item_groups: JSON list."""
    production_name = (production_name or "").strip()
    if not production_name:
        frappe.throw(_("Kitchen name is required"))

    if isinstance(item_groups, str):
        try:
            item_groups = json.loads(item_groups)
        except Exception:
            item_groups = [g.strip() for g in item_groups.split(",") if g.strip()]
    item_groups = [g for g in (item_groups or []) if g]

    if name and frappe.db.exists("Production Unit", name):
        if name != production_name:
            frappe.rename_doc("Production Unit", name, production_name, force=True)
        doc = frappe.get_doc("Production Unit", production_name)
        doc.production_name = production_name
    else:
        doc = frappe.new_doc("Production Unit")
        doc.production_name = production_name
        rest, br = _default_restaurant_branch()
        doc.restaurant = rest
        doc.branch = branch or br

    doc.set("item_groups", [])
    for ig in item_groups:
        doc.append("item_groups", {"item_group": ig})
    doc.save(ignore_permissions=True)

    # Keep each category in ONE kitchen only (same branch).
    other_filters = {"name": ["!=", doc.name]}
    if doc.get("branch"):
        other_filters["branch"] = doc.branch
    if item_groups:
        for other in frappe.get_all("Production Unit", filters=other_filters, fields=["name"]):
            od = frappe.get_doc("Production Unit", other.name)
            kept = [r for r in od.item_groups if r.item_group not in item_groups]
            if len(kept) != len(od.item_groups):
                od.set("item_groups", [])
                for r in kept:
                    od.append("item_groups", {"item_group": r.item_group})
                od.save(ignore_permissions=True)

    frappe.db.commit()
    return {
        "name": doc.name,
        "production_name": doc.production_name,
        "item_groups": [r.item_group for r in doc.item_groups],
    }


@frappe.whitelist()
def delete_kitchen(name):
    """Delete a kitchen. Refuses to delete the last one (routing needs >=1)."""
    if not frappe.db.exists("Production Unit", name):
        return {"ok": True}
    if frappe.db.count("Production Unit") <= 1:
        frappe.throw(_("At least one kitchen is required."))
    frappe.delete_doc("Production Unit", name, ignore_permissions=True, force=True)
    frappe.db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Per-user kitchen assignment: a Kitchen-role staff member sees ONLY their
# kitchen's tickets; Owner / Manager see ALL. Stored on the User as a plain
# Data field so there is no Link validation to trip over.
# ---------------------------------------------------------------------------

def _ensure_user_kitchen_field():
    if not frappe.db.exists(
        "Custom Field", {"dt": "User", "fieldname": "custom_kitchen_station"}
    ):
        from frappe.custom.doctype.custom_field.custom_field import create_custom_field
        create_custom_field(
            "User",
            {
                "fieldname": "custom_kitchen_station",
                "label": "Kitchen Station",
                "fieldtype": "Data",
                "insert_after": "email",
            },
        )


@frappe.whitelist()
def set_user_kitchen(email, kitchen_station=None):
    """Assign (or clear) a staff member's kitchen. Empty clears it (sees all,
    or the device setting as before)."""
    _ensure_user_kitchen_field()
    station = (kitchen_station or "").strip()
    if frappe.db.exists("User", email):
        frappe.db.set_value("User", email, "custom_kitchen_station", station)
        frappe.db.commit()
    return {"ok": True, "email": email, "kitchen_station": station}


@frappe.whitelist()
def get_user_kitchen(email):
    _ensure_user_kitchen_field()
    return {
        "email": email,
        "kitchen_station": frappe.db.get_value("User", email, "custom_kitchen_station") or "",
    }


@frappe.whitelist()
def get_kitchen_assignments():
    """{email: category} for every staff member with a kitchen/category set —
    used to show the assigned category on the staff cards."""
    _ensure_user_kitchen_field()
    rows = frappe.get_all(
        "User",
        filters={"custom_kitchen_station": ["not in", ["", None]]},
        fields=["name", "custom_kitchen_station"],
    )
    return {r["name"]: r["custom_kitchen_station"] for r in rows if r.get("custom_kitchen_station")}


@frappe.whitelist()
def get_my_kitchen(operator_email=None):
    """The current operator's assigned kitchen + whether they see every ticket.
    operator_email lets a PIN-switched cook be filtered by THEIR identity rather
    than the device's backend login session (PIN switching keeps the device
    session). Owner (no custom_pos_role) and Manager/System Manager => see_all."""
    _ensure_user_kitchen_field()
    user = (operator_email or "").strip()
    if not user or not frappe.db.exists("User", user):
        user = frappe.session.user
    station = frappe.db.get_value("User", user, "custom_kitchen_station") or ""
    roles = frappe.get_roles(user)
    pos_role = (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()
    see_all = (
        "System Manager" in roles
        or "manager" in pos_role
        or pos_role == ""
    )
    return {"kitchen_station": station, "see_all": 1 if see_all else 0}


@frappe.whitelist()
def fire_kot(invoice_id):
    """Fire the kitchen ticket for an existing POS Invoice. Used by pay-first
    takeaway so the kitchen only starts AFTER payment is collected."""
    if not invoice_id or not frappe.db.exists("POS Invoice", invoice_id):
        return {"ok": False, "error": "invoice not found"}
    inv = frappe.get_doc("POS Invoice", invoice_id)
    try:
        from aidots_hospitality.restaurant_operations.api.kot import sync_order_kot
        sync_order_kot(
            invoice_id=inv.name,
            customer=inv.customer,
            restaurant_table=inv.get("custom_restaurant_table"),
            comments=None,
            pos_profile_id=inv.get("pos_profile"),
        )
        frappe.db.commit()
        return {"ok": True}
    except Exception as e:
        frappe.log_error(f"fire_kot error: {e}", "KOT Error")
        return {"ok": False, "error": str(e)[:120]}
