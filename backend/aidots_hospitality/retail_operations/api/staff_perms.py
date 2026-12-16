import frappe
import json

# Per-shop STAFF ROLE permissions.
#
# SOURCE OF TRUTH: the "POS Staff Role" DocType — each role is a real, browsable
# backend record (/app/pos-staff-role) that a manager can add/edit/delete, both
# from Frappe Desk and from the app. We also mirror the roles into the legacy
# `pos_roles_config` default so older readers keep working. Sites that don't have
# the DocType yet fall back entirely to the JSON config (no behaviour change).
#
# "Manager" is implicit full-access and is NOT stored (never a record).

_KEY = "pos_staff_permissions"      # legacy cashier config
_ROLES_KEY = "pos_roles_config"     # legacy roles registry (now a mirror)
_DT = "POS Staff Role"

_PERM_KEYS = [
    "can_discount", "can_refund", "can_view_reports", "can_edit_price",
    "can_delete_bill", "can_view_inventory", "can_view_customers",
    "can_view_khata", "can_view_purchase", "can_view_kitchen",
    "can_view_home", "can_view_tables", "can_view_menu",
    "can_view_orders", "can_view_my_shift", "can_view_revenue",
    "can_dash_orders", "can_dash_sales", "can_dash_avg", "can_dash_active", "can_dash_revenue", "can_dash_topitems", "can_dash_tables", "can_dash_kot",
]

_FIELDS = {
    "can_discount": 0, "max_discount_percent": 0, "can_refund": 0,
    "can_view_reports": 0, "can_edit_price": 0, "can_delete_bill": 0,
    "can_view_inventory": 0, "can_view_customers": 0, "can_view_khata": 0,
    "can_view_purchase": 0, "can_view_kitchen": 1,
    "can_view_home": 1, "can_view_tables": 1, "can_view_menu": 1,
    "can_view_orders": 1, "can_view_my_shift": 1, "can_view_revenue": 0,
    "can_dash_orders": 1, "can_dash_sales": 0, "can_dash_avg": 0, "can_dash_active": 1, "can_dash_revenue": 0, "can_dash_topitems": 0, "can_dash_tables": 1, "can_dash_kot": 1,
}

_SEED = {
    "cashier": {"can_view_inventory": 1, "can_view_customers": 1,
                "can_view_khata": 1, "can_view_kitchen": 1},
    "salesman": {"can_view_customers": 1, "can_view_khata": 1,
                 "can_view_kitchen": 1},
}

_PROTECTED = {"cashier", "salesman", "waiter"}


def _clean(cfg):
    out = dict(_FIELDS)
    if isinstance(cfg, dict):
        for k in _FIELDS:
            if k in cfg and cfg[k] is not None:
                out[k] = cfg[k]
    return out


def _use_doctype():
    try:
        return bool(frappe.db.exists("DocType", _DT))
    except Exception:
        return False


def _doc_perm_keys():
    """Only the perm keys that actually exist as columns on the DocType, so a
    site whose schema predates a new key never errors on SELECT/SET."""
    return [k for k in _PERM_KEYS if frappe.db.has_column(_DT, k)]


def _doc_to_cfg(d):
    cfg = {}
    for k in _PERM_KEYS:
        v = d.get(k)
        if v is None:  # column absent on this site -> use the default
            v = _FIELDS.get(k, 0)
        cfg[k] = 1 if v else 0
    cfg["max_discount_percent"] = int(d.get("max_discount_percent") or 0)
    return cfg


def _find_role_doc(role):
    """Return the POS Staff Role record name matching a role (case-insensitive),
    or None."""
    want = (role or "").strip().lower()
    for r in frappe.get_all(_DT, fields=["name", "role_name"]):
        if (r.get("role_name") or r.get("name") or "").strip().lower() == want:
            return r.get("name")
    return None


def _mirror_json(roles):
    """Keep the legacy JSON defaults in sync so older readers still work."""
    try:
        frappe.db.set_default(_ROLES_KEY, json.dumps(roles))
        if "cashier" in roles:
            frappe.db.set_default(_KEY, json.dumps(roles["cashier"]))
        frappe.db.commit()
    except Exception:
        pass


def _active_branch():
    """Active outlet (branch) for per-branch role configs, or None = base
    (All-branches / retail)."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


def _branch_key(branch):
    return "pos_roles_cfg:" + (branch or "")


def _save_branch_roles(branch, roles):
    try:
        frappe.db.set_default(_branch_key(branch), json.dumps(roles))
        frappe.db.commit()
    except Exception:
        pass


def _load_roles(branch=None):
    """Role->config for a BRANCH (per-branch permissions), or the base/site
    config when branch is None. A branch COPIES the base on first access, then
    diverges as the manager edits it."""
    if branch:
        raw = frappe.db.get_default(_branch_key(branch))
        if raw:
            try:
                data = json.loads(raw)
                if isinstance(data, dict) and data:
                    return {k.lower(): _clean(v) for k, v in data.items()}
            except Exception:
                pass
        base = _load_base_roles()
        _save_branch_roles(branch, base)
        return base
    return _load_base_roles()


def _load_base_roles():
    """Return {role_key: config}. Reads the POS Staff Role records when present,
    else the legacy JSON config (seeding it on first use)."""
    if _use_doctype():
        docs = frappe.get_all(
            _DT,
            fields=["name", "role_name", "max_discount_percent"] + _doc_perm_keys(),
            order_by="is_protected desc, creation asc")
        if docs:
            out = {}
            for d in docs:
                key = (d.get("role_name") or d.get("name") or "").strip().lower()
                if key:
                    out[key] = _doc_to_cfg(d)
            _mirror_json(out)
            return out
        # DocType exists but empty -> fall through to seed, then it'll be
        # populated by the one-time migration separately.

    raw = frappe.db.get_default(_ROLES_KEY)
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data:
                return {k.lower(): _clean(v) for k, v in data.items()}
        except Exception:
            pass
    roles = {k: _clean(v) for k, v in _SEED.items()}
    legacy = frappe.db.get_default(_KEY)
    if legacy:
        try:
            roles["cashier"] = _clean(json.loads(legacy))
        except Exception:
            pass
    _mirror_json(roles)
    return roles


def _save_role_doc(role, cfg):
    """Create/update a POS Staff Role record (source of truth)."""
    display = (role or "").strip()
    if display.lower() == "salesman" and _is_restaurant_shop():
        display = "Waiter"
    name = _find_role_doc(display)
    if name:
        d = frappe.get_doc(_DT, name)
    else:
        d = frappe.new_doc(_DT)
        d.role_name = display
    for k in _doc_perm_keys():
        setattr(d, k, 1 if cfg.get(k) else 0)
    d.max_discount_percent = int(cfg.get("max_discount_percent") or 0)
    d.flags.ignore_permissions = True
    d.save(ignore_permissions=True)
    frappe.db.commit()


@frappe.whitelist()
def get_staff_roles():
    """{ "roles": ["Manager", "Cashier", "Waiter", ...], "configs": {..} }.
    Manager is implicit full-access and carries no config."""
    roles = _load_roles(_active_branch())
    names = ["Manager"] + [r.title() for r in roles.keys()]
    configs = roles
    # Legacy JSON sites store the restaurant waiter as "salesman"; show it as
    # "Waiter". (DocType sites already store "Waiter", so this is a no-op there.)
    if _is_restaurant_shop() and "salesman" in configs and "waiter" not in configs:
        names = ["Waiter" if n.lower() == "salesman" else n for n in names]
        configs = dict(configs)
        configs["waiter"] = configs.pop("salesman")
    return {"roles": names, "configs": configs}


def _is_restaurant_shop():
    try:
        if frappe.db.get_value("Restaurant", {"active_menu": ["!=", ""]}, "name"):
            return True
        if frappe.db.exists("Restaurant", {}):
            return True
    except Exception:
        pass
    try:
        for pr in frappe.get_all("POS Profile",
                                 fields=["name", "custom_restaurant"]):
            if pr.get("custom_restaurant"):
                return True
    except Exception:
        pass
    return False


def _require_manager(action="perform this action"):
    u = frappe.session.user
    if u == "Administrator":
        return
    roles = set(frappe.get_roles(u))
    pos_role = ""
    if frappe.db.has_column("User", "custom_pos_role"):
        pos_role = (frappe.db.get_value("User", u, "custom_pos_role") or "").strip().lower()
    if "System Manager" in roles or pos_role in ("manager", "owner", "admin", "administrator"):
        return
    frappe.throw("Only a manager can {0}.".format(action), frappe.PermissionError)


@frappe.whitelist()
def set_staff_role(role, config):
    """Create or update a non-manager role (writes the POS Staff Role record)."""
    _require_manager()
    key = (role or "").strip().lower()
    if not key:
        frappe.throw("Role name required")
    if key in ("manager", "owner", "admin", "administrator"):
        frappe.throw("Manager/Owner is always full access and can't be edited")
    if isinstance(config, str):
        config = json.loads(config)
    cfg = _clean(config)
    _b = _active_branch()
    if _b:
        roles = _load_roles(_b)
        rkey = key
        if rkey == "waiter" and "waiter" not in roles and "salesman" in roles:
            rkey = "salesman"
        roles[rkey] = cfg
        _save_branch_roles(_b, roles)
        return {"role": role, "config": cfg}
    if _use_doctype():
        _save_role_doc(role, cfg)
    # mirror the full registry to JSON
    roles = _load_roles()
    if not _use_doctype():
        roles[key] = cfg
    _mirror_json(roles)
    return {"role": role, "config": cfg}


@frappe.whitelist()
def delete_staff_role(role):
    """Delete a custom role (built-in Cashier/Waiter can't be deleted)."""
    _require_manager()
    key = (role or "").strip().lower()
    _b = _active_branch()
    if _b:
        roles = _load_roles(_b)
        rkey = key
        if rkey == "waiter" and "waiter" not in roles and "salesman" in roles:
            rkey = "salesman"
        if rkey in _PROTECTED or rkey in ("manager", "owner", "admin"):
            frappe.throw("This role can't be deleted")
        if rkey in roles:
            del roles[rkey]
            _save_branch_roles(_b, roles)
        return {"deleted": role, "roles": list(roles.keys())}
    if _use_doctype():
        name = _find_role_doc(role)
        if name:
            if frappe.db.get_value(_DT, name, "is_protected"):
                frappe.throw("This role can't be deleted")
            frappe.delete_doc(_DT, name, ignore_permissions=True, force=True)
            frappe.db.commit()
    else:
        if key in _PROTECTED or key in ("manager", "owner", "admin"):
            frappe.throw("This role can't be deleted")
    roles = _load_roles()
    if not _use_doctype() and key in roles:
        del roles[key]
    _mirror_json(roles)
    return {"deleted": role, "roles": list(roles.keys())}


# --- Backward-compatible single-Cashier API (older app builds) --------------
@frappe.whitelist()
def get_staff_permissions():
    roles = _load_roles(_active_branch())
    return roles.get("cashier", _clean(_SEED["cashier"]))


@frappe.whitelist()
def set_staff_permissions(config):
    _require_manager()
    if isinstance(config, str):
        config = json.loads(config)
    cfg = _clean(config)
    _b = _active_branch()
    if _b:
        roles = _load_roles(_b)
        roles["cashier"] = cfg
        _save_branch_roles(_b, roles)
        return cfg
    if _use_doctype():
        _save_role_doc("Cashier", cfg)
    roles = _load_roles()
    if not _use_doctype():
        roles["cashier"] = cfg
    _mirror_json(roles)
    return cfg


# ---------------------------------------------------------------------------
# Provisioning: ensure the POS Staff Role DocType exists on this site and has
# sensible, DISTINCT per-role defaults. Without this a brand-new shop has no
# DocType, so every role falls back to the permissive legacy-JSON default and
# all roles show the same screens. Idempotent: creates the DocType only if
# missing, and seeds a role only if it has no record yet (never overwrites a
# role the manager already configured).
# ---------------------------------------------------------------------------
_DT_FIELD_DEFS = [
    ("role_name", "Role Name", "Data", None, 1),
    ("is_protected", "Built-in (cannot delete)", "Check", "0", 0),
    ("sec_actions", "Actions (billing)", "Section Break", None, 0),
    ("can_discount", "Give discount", "Check", "0", 0),
    ("max_discount_percent", "Max discount %", "Int", None, 0),
    ("can_refund", "Process returns / refund", "Check", "0", 0),
    ("can_edit_price", "Edit item price", "Check", "0", 0),
    ("can_delete_bill", "Void / delete a bill", "Check", "0", 0),
    ("can_view_reports", "View reports", "Check", "0", 0),
    ("sec_menus", "Screen access", "Section Break", None, 0),
    ("can_view_kitchen", "Kitchen (KDS)", "Check", "0", 0),
    ("can_view_inventory", "Inventory", "Check", "0", 0),
    ("can_view_customers", "Customers", "Check", "0", 0),
    ("can_view_khata", "Khata / Udhaar", "Check", "0", 0),
    ("can_view_purchase", "Purchase", "Check", "0", 0),
    ("can_view_home", "Home / Dashboard", "Check", "0", 0),
    ("can_view_tables", "Tables", "Check", "0", 0),
    ("can_view_menu", "Menu", "Check", "0", 0),
    ("can_view_orders", "Orders", "Check", "0", 0),
    ("can_view_my_shift", "My Shift", "Check", "0", 0),
    ("can_view_revenue", "Show sales/revenue on dashboard", "Check", "0", 0),
    ("sec_dashboard", "Dashboard cards", "Section Break", None, 0),
    ("can_dash_orders", "Dashboard: Total Orders", "Check", "1", 0),
    ("can_dash_sales", "Dashboard: Total Sales", "Check", "0", 0),
    ("can_dash_avg", "Dashboard: Average Order Value", "Check", "0", 0),
    ("can_dash_active", "Dashboard: Active Orders", "Check", "1", 0),
    ("can_dash_revenue", "Dashboard: Total Revenue chart", "Check", "0", 0),
    ("can_dash_topitems", "Dashboard: Top Selling Items", "Check", "0", 0),
    ("can_dash_tables", "Dashboard: Tables status", "Check", "1", 0),
    ("can_dash_kot", "Dashboard: Pending KOT", "Check", "1", 0),
]

# Home = the revenue/sales dashboard -> MANAGER ONLY. Non-managers never get
# can_view_home, so staff never see shop revenue.
_RESTAURANT_SEED = {
    "Waiter": {"can_view_tables": 1, "can_view_menu": 1,
               "can_view_kitchen": 1, "can_view_my_shift": 1},
    "Cashier": {"can_view_tables": 1, "can_view_orders": 1, "can_view_khata": 1,
                "can_view_customers": 1, "can_view_inventory": 1,
                "can_view_my_shift": 1},
    "Kitchen": {"can_view_kitchen": 1, "can_view_my_shift": 1},
}
_RETAIL_SEED = {
    "Cashier": {"can_view_inventory": 1, "can_view_customers": 1,
                "can_view_khata": 1, "can_view_my_shift": 1},
    "Salesman": {"can_view_customers": 1, "can_view_my_shift": 1},
}


def _ensure_staff_role_doctype():
    if frappe.db.exists("DocType", _DT):
        return False
    doc = frappe.new_doc("DocType")
    doc.name = _DT
    doc.module = "AIDOTS Hospitality"
    doc.custom = 1
    doc.autoname = "field:role_name"
    doc.naming_rule = "By fieldname"
    for fn, label, ft, default, reqd in _DT_FIELD_DEFS:
        row = {"fieldname": fn, "label": label, "fieldtype": ft, "reqd": reqd}
        if default is not None:
            row["default"] = default
        doc.append("fields", row)
    doc.append("permissions",
               {"role": "System Manager", "read": 1, "write": 1,
                "create": 1, "delete": 1})
    doc.flags.ignore_permissions = True
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return True


def _ensure_dt_fields():
    """Add any _DT_FIELD_DEFS columns that are MISSING on an already-existing
    POS Staff Role DocType (new keys shipped after a shop was provisioned).
    Idempotent — only creates a column when it is absent."""
    if not frappe.db.exists("DocType", _DT):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import (
            create_custom_field,
        )
    except Exception:
        return
    prev = None
    for fn, label, ft, default, reqd in _DT_FIELD_DEFS:
        if fn == "role_name":
            prev = fn
            continue
        if not frappe.db.has_column(_DT, fn):
            df = {"fieldname": fn, "label": label, "fieldtype": ft,
                  "reqd": reqd}
            if default is not None:
                df["default"] = default
            if prev:
                df["insert_after"] = prev
            try:
                create_custom_field(_DT, df)
            except Exception:
                frappe.log_error(frappe.get_traceback(),
                                 "ensure_dt_fields: %s" % fn)
        prev = fn
    frappe.db.commit()


def ensure_staff_roles(business_type=None):
    """Create the POS Staff Role DocType (if missing) + seed distinct per-role
    defaults for this shop's business type. Safe to call repeatedly."""
    try:
        _ensure_staff_role_doctype()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "ensure_staff_roles: doctype")
        return
    try:
        _ensure_dt_fields()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "ensure_staff_roles: fields")
    is_resto = False
    try:
        if business_type:
            from aidots_hospitality.tenant.starter_data import is_restaurant_type
            is_resto = is_restaurant_type(business_type)
        else:
            is_resto = _is_restaurant_shop()
    except Exception:
        try:
            is_resto = _is_restaurant_shop()
        except Exception:
            is_resto = False
    seed = _RESTAURANT_SEED if is_resto else _RETAIL_SEED
    for role_name, overrides in seed.items():
        try:
            if _find_role_doc(role_name):
                continue
            cfg = {}
            for k in _PERM_KEYS:
                cfg[k] = 0
            cfg["max_discount_percent"] = 0
            cfg.update(overrides)
            d = frappe.new_doc(_DT)
            d.role_name = role_name
            d.is_protected = 1
            for k, v in cfg.items():
                setattr(d, k, v)
            d.flags.ignore_permissions = True
            d.insert(ignore_permissions=True)
        except Exception:
            frappe.log_error(frappe.get_traceback(),
                             "ensure_staff_roles: seed %s" % role_name)
    frappe.db.commit()
