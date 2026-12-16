import frappe
import json
from frappe import _
from frappe.utils import now_datetime


@frappe.whitelist()
def get_pos_config(restaurant=None):
    """
    Get POS App Config for the current site.
    If restaurant is specified, get config for that restaurant.
    Otherwise, return the most recent configured config.
    """
    filters = {}
    if restaurant:
        filters["restaurant"] = restaurant

    # Try to find an existing config
    configs = frappe.get_all(
        "POS App Config",
        filters=filters,
        fields=["name"],
        order_by="modified desc",
        limit=1,
    )

    if not configs:
        return {"status": "not_found", "config": None}

    doc = frappe.get_doc("POS App Config", configs[0].name)

    config_data = {
        "name": doc.name,
        "business_name": doc.business_name,
        "template": doc.template,
        "app_mode": doc.app_mode or "fullPOS",
        "pos_mode": _resolved_shop_mode(),
        "restaurant": doc.restaurant,
        "is_configured": bool(doc.is_configured),
        "language": _resolved_shop_language(),
        "is_demo_mode": bool(doc.is_demo_mode),
        "configured_at": str(doc.configured_at) if doc.configured_at else None,
        "table_count": doc.table_count or 0,
        "room_count": doc.room_count or 0,
        "default_order_type": doc.default_order_type or "Dine In",
        "require_customer": bool(doc.require_customer),
        "enabled_modules": _parse_json(doc.enabled_modules, []),
        "enabled_features": _parse_json(doc.enabled_features, {}),
        "order_types": _parse_json(doc.order_types, []),
        "payment_methods": _parse_json(doc.payment_methods, ["Cash", "Card", "UPI"]),
        "menu_courses": _parse_json(doc.menu_courses, []),
        "production_units": _parse_json(doc.production_units, []),
        "room_names": _parse_json(doc.room_names, []),
        "item_customizations": _parse_json(doc.item_customizations, []),
    }

    return {"status": "success", "config": config_data}


@frappe.whitelist()
def save_pos_config(config_data):
    """
    Save or update POS App Config.
    If a config already exists (by name or restaurant), update it.
    Otherwise, create a new one.
    """
    if isinstance(config_data, str):
        config_data = json.loads(config_data)

    config_name = config_data.get("name")
    restaurant = config_data.get("restaurant")

    doc = None

    # Try to find existing config by name
    if config_name and frappe.db.exists("POS App Config", config_name):
        doc = frappe.get_doc("POS App Config", config_name)
    # Try by restaurant link
    elif restaurant:
        existing = frappe.get_all(
            "POS App Config",
            filters={"restaurant": restaurant},
            fields=["name"],
            limit=1,
        )
        if existing:
            doc = frappe.get_doc("POS App Config", existing[0].name)

    # If no existing doc and no specific name, check for any existing config
    if not doc:
        existing = frappe.get_all(
            "POS App Config",
            fields=["name"],
            order_by="modified desc",
            limit=1,
        )
        if existing:
            doc = frappe.get_doc("POS App Config", existing[0].name)

    if not doc:
        doc = frappe.new_doc("POS App Config")

    # Update fields
    doc.business_name = config_data.get("business_name", "")
    doc.template = config_data.get("template", "")
    doc.app_mode = config_data.get("app_mode", "fullPOS")
    doc.table_count = config_data.get("table_count", 0)
    doc.room_count = config_data.get("room_count", 0)
    doc.default_order_type = config_data.get("default_order_type", "Dine In")
    doc.require_customer = config_data.get("require_customer", False)
    doc.is_configured = config_data.get("is_configured", True)
    doc.is_demo_mode = config_data.get("is_demo_mode", False)

    if restaurant:
        doc.restaurant = restaurant

    if not doc.configured_at and doc.is_configured:
        doc.configured_at = now_datetime()

    # Set JSON fields
    doc.enabled_modules = _to_json(config_data.get("enabled_modules", []))
    doc.enabled_features = _to_json(config_data.get("enabled_features", {}))
    doc.order_types = _to_json(config_data.get("order_types", []))
    doc.payment_methods = _to_json(config_data.get("payment_methods", ["Cash", "Card", "UPI"]))
    doc.menu_courses = _to_json(config_data.get("menu_courses", []))
    doc.production_units = _to_json(config_data.get("production_units", []))
    doc.room_names = _to_json(config_data.get("room_names", []))
    doc.item_customizations = _to_json(config_data.get("item_customizations", []))

    doc.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "success",
        "name": doc.name,
        "message": _("POS configuration saved successfully"),
    }


def _parse_json(value, default=None):
    """Safely parse a JSON string, returning default on failure."""
    if not value:
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default


def _to_json(value):
    """Convert a value to a JSON string for storage."""
    if isinstance(value, str):
        return value
    return json.dumps(value)


def _detect_shop_mode():
    """Reliable retail-vs-restaurant for THIS site. Restaurant shops have real
    Restaurant Tables / Menu Courses / Production Units (retail has none); the
    POS App Config feature flags are NOT reliable here. Falls back to the config
    template / kitchen features, else retail."""
    import json
    try:
        if (frappe.db.count("Restaurant Table") > 0
                or frappe.db.count("Menu Course") > 0
                or frappe.db.count("Production Unit") > 0):
            return "restaurant"
    except Exception:
        pass
    try:
        rows = frappe.get_all("POS App Config", fields=["name"],
                              order_by="modified desc", limit=1)
        if rows:
            doc = frappe.get_doc("POS App Config", rows[0].name)

            def _loads(v, d):
                try:
                    return json.loads(v) if isinstance(v, str) and v else (v or d)
                except Exception:
                    return d
            tmpl = _loads(doc.template, None)
            feats = _loads(doc.enabled_features, {}) or {}
            if tmpl and tmpl.get("hasTables"):
                return "restaurant"
            if feats.get("kitchen") or feats.get("kot") or feats.get("tables"):
                return "restaurant"
    except Exception:
        pass
    return "retail"


@frappe.whitelist(allow_guest=True)
def get_shop_mode():
    """PUBLIC (guest): which POS mode this shop runs (retail/restaurant) + its
    name + logo, so the LOGIN page can show the right mode BEFORE sign-in.
    Each shop is its own site. Non-sensitive."""
    mode = _resolved_shop_mode()
    business_name = ""
    logo = None
    try:
        rows = frappe.db.sql(
            "SELECT business_name FROM `tabPOS App Config` ORDER BY modified DESC LIMIT 1")
        if rows and rows[0][0]:
            business_name = rows[0][0]
    except Exception:
        pass
    try:
        c = frappe.db.sql("SELECT name, custom_shop_logo FROM `tabCompany` LIMIT 1")
        if c:
            if not business_name:
                business_name = c[0][0] or ""
            logo = c[0][1]
    except Exception:
        pass
    return {"mode": mode, "business_name": business_name, "logo": logo}


def _resolved_shop_mode():
    """This shop mode: the explicitly STORED mode if an owner set it, else a
    best-effort auto-detect. Stored wins because the POS config alone cannot
    reliably tell retail from restaurant -- all sites share one default config."""
    try:
        stored = frappe.db.get_default("pos_shop_mode")
        if stored in ("retail", "restaurant"):
            return stored
    except Exception:
        pass
    return _detect_shop_mode()


def _owner_or_manager():
    """Owner (System Manager) or a shop/branch Manager may change shop-wide
    settings. Cashier / Waiter may not. Mirrors the app role model used by
    _can_accept_web_order / _is_owner."""
    user = frappe.session.user
    if user == "Administrator":
        return True
    if "System Manager" in set(frappe.get_roles(user) or []):
        return True
    pos_role = (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()
    return pos_role in ("owner", "manager", "branch manager")


@frappe.whitelist()
def set_shop_mode(mode):
    """Persist this shop POS mode (retail|restaurant) for ALL its devices."""
    if not _owner_or_manager():
        frappe.throw(_("Only an owner or manager can change this."), frappe.PermissionError)
    mode = (mode or "").strip().lower()
    if mode not in ("retail", "restaurant"):
        frappe.throw("mode must be retail or restaurant")
    frappe.db.set_default("pos_shop_mode", mode)
    frappe.db.commit()
    return {"ok": True, "mode": mode}


def _resolved_shop_language():
    """This shop's UI language code (e.g. 'en', 'hi', 'mr'). Stored per shop as a
    DefaultValue; empty string when the owner hasn't chosen one."""
    try:
        return frappe.db.get_default("pos_shop_language") or ""
    except Exception:
        return ""


@frappe.whitelist()
def get_shop_language():
    """Return this shop's chosen UI language ('' if not set)."""
    return {"language": _resolved_shop_language()}


@frappe.whitelist()
def set_shop_language(language):
    """Persist this shop's UI language (e.g. en|hi|mr) for ALL its devices."""
    code = (language or "").strip().lower()
    # Keep it to a short language code; empty clears it (fall back to device).
    if len(code) > 8:
        frappe.throw("Invalid language code")
    frappe.db.set_default("pos_shop_language", code)
    frappe.db.commit()
    return {"ok": True, "language": code}


# ---------------------------------------------------------------------------
# Kitchen (KOT) vs Counter mode — per shop. A counter shop (vada stall, snack
# counter) bills directly with no kitchen ticket. Stored exactly like
# pos_shop_mode (a per-site default) so it is non-breaking; defaults to kitchen
# ON so existing shops are unchanged until an owner turns it off.
# ---------------------------------------------------------------------------
@frappe.whitelist(allow_guest=True)
def get_kitchen_mode():
    """PUBLIC (guest): whether this shop uses a kitchen (KOT) or bills directly
    at a counter. Guest-readable so the QR ordering website can later show the
    right order flow. `stored` tells callers if an owner has explicitly set it."""
    v = None
    try:
        v = frappe.db.get_default("pos_kitchen_mode")
    except Exception:
        v = None
    stored = v in ("kitchen", "counter")
    enabled = (v != "counter")  # default = kitchen ON when nothing stored
    return {"kitchen_enabled": enabled, "stored": stored,
            "mode": "counter" if not enabled else "kitchen"}


@frappe.whitelist()
def set_kitchen_mode(enabled=1):
    """Persist whether this shop uses a kitchen (KOT) for ALL its devices.
    enabled falsey => counter shop (no KOT)."""
    if not _owner_or_manager():
        frappe.throw(_("Only an owner or manager can change this."), frappe.PermissionError)
    on = str(enabled).strip().lower() in ("1", "true", "yes", "on")
    frappe.db.set_default("pos_kitchen_mode", "kitchen" if on else "counter")
    frappe.db.commit()
    return {"ok": True, "kitchen_enabled": on}
