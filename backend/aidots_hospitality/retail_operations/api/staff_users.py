"""Per-staff backend login (Option A).

Each staff member is a real Frappe User on the shop's site with their own
email + password. A custom field `custom_pos_role` holds the POS role
(manager / cashier / waiter / custom). Permissions per role continue to live in
`staff_perms.pos_roles_config`; this module only manages the USERS and tells the
app which role a logged-in user has (`whoami_pos`) so it can show the right
screens.

Security model (v1):
  * Staff users get the shop's OPERATIONAL roles (so POS works) MINUS
    System Manager — they cannot administer users / system settings.
  * All Desk modules are blocked (`block_modules`) so the app is their only UI.
  * Managers keep System Manager (full access).
Hardening still open (documented): a dedicated desk_access=0 permission role for
full Desk isolation.
"""

import frappe
from frappe import _

# Roles never copied onto a staff user (admin / system power).
_ADMIN_DENY = {"System Manager", "Administrator"}
# POS role keys that mean "full access".
_MANAGER_KEYS = {"manager", "owner", "admin", "administrator"}
# Where each role lands after login.
_HOME_ROUTE = {
    "manager": "tables",
    "cashier": "orders",
    "waiter": "tables",
}


def _pos_role_of(user):
    """Safe read of custom_pos_role (returns '' if the field isn't created yet)."""
    if not frappe.db.has_column("User", "custom_pos_role"):
        return ""
    return (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()


def _require_manager():
    """Only a manager (System Manager or custom_pos_role=manager) may manage staff."""
    u = frappe.session.user
    if u == "Administrator":
        return
    roles = set(frappe.get_roles(u))
    if "System Manager" in roles or _pos_role_of(u) in _MANAGER_KEYS:
        return
    frappe.throw(_("Only a manager can manage staff."), frappe.PermissionError)


def _is_owner(user=None):
    """OWNER = full access + the only role that can create Managers / assign
    branches. = Administrator or a System Manager (registration account)."""
    u = user or frappe.session.user
    if u == "Administrator":
        return True
    return "System Manager" in set(frappe.get_roles(u))


def _require_owner(action="do this"):
    if not _is_owner():
        frappe.throw(_("Only the owner can {0}.").format(action),
                     frappe.PermissionError)


def _my_branch(user=None):
    """The logged-in user's own assigned branch (custom_pos_outlet), or ''."""
    u = user or frappe.session.user
    if frappe.db.has_column("User", "custom_pos_outlet"):
        return (frappe.db.get_value("User", u, "custom_pos_outlet") or "").strip()
    return ""


def _require_can_manage_target(email):
    """The owner manages any staff; a BRANCH manager only staff on their OWN
    branch."""
    if _is_owner():
        return
    mine = _my_branch()
    theirs = ""
    if frappe.db.has_column("User", "custom_pos_outlet"):
        theirs = (frappe.db.get_value("User", email, "custom_pos_outlet") or "").strip()
    if not mine or theirs != mine:
        frappe.throw(_("You can only manage staff of your own branch."),
                     frappe.PermissionError)


def _ensure_custom_field():
    """Create the custom_pos_role + custom_pos_outlet fields on User once."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    if not frappe.db.has_column("User", "custom_pos_role"):
        create_custom_field("User", {
            "fieldname": "custom_pos_role",
            "label": "POS Role",
            "fieldtype": "Data",
            "insert_after": "user_type",
            "read_only": 1,
            "no_copy": 1,
        })
        frappe.db.commit()
    if not frappe.db.has_column("User", "custom_pos_outlet"):
        create_custom_field("User", {
            "fieldname": "custom_pos_outlet",
            "label": "POS Outlet / Branch",
            "fieldtype": "Data",
            "insert_after": "custom_pos_role",
            "no_copy": 1,
        })
        frappe.db.commit()


def _active_branch():
    """The concrete branch to scope staff to, or None to span ALL branches
    (manager's All-branches view, retail, or no outlets). Safe no-op on error."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import (
            outlet_filter,
        )
        return outlet_filter()
    except Exception:
        return None


def _shop_owner():
    """The shop's primary System User (the account the device was set up with)."""
    rows = frappe.get_all(
        "User",
        filters={"user_type": "System User", "enabled": 1,
                 "name": ["not in", ["Administrator", "Guest"]]},
        pluck="name", order_by="creation asc", limit=1)
    return rows[0] if rows else None


# Roles that enable RESTAURANT operations (create Restaurant Order / KOT, manage
# tables). The shop owner relies on System Manager for these, which staff don't
# get — so grant them explicitly when they exist, or restaurant staff can't take
# orders.
_EXTRA_OP_ROLES = ["Restaurant User", "Restaurant Manager", "Kitchen User",
                   "Restaurant Cashier"]


def _operational_roles():
    """The POS-operational role set to grant staff: the shop owner's roles minus
    admin/system roles, PLUS the restaurant operation roles. Falls back to a sane
    default if nothing is found."""
    owner = _shop_owner()
    roles = set(frappe.get_roles(owner)) if owner else set()
    roles = {r for r in roles if r not in _ADMIN_DENY}
    if not roles:
        roles = {"Sales Manager", "Stock Manager", "Accounts User", "Item Manager"}
    for r in _EXTRA_OP_ROLES:
        if frappe.db.exists("Role", r):
            roles.add(r)
    return sorted(roles)


def _all_modules():
    return frappe.get_all("Module Def", pluck="name")


def _role_perms(role_key, branch=None):
    """Permission config for a role (manager = full access). PER-BRANCH: resolved
    by `branch` -- when None, the LOGGED-IN staff's HOME branch
    (User.custom_pos_outlet) -- so the same role can have different powers at
    different branches. Enforcement always uses the staff's own branch, not the
    manager's current outlet-switcher selection."""
    from aidots_hospitality.retail_operations.api import staff_perms as sp
    key = (role_key or "").lower()
    if key in _MANAGER_KEYS:
        # full access
        full = {f: 1 for f in ("can_discount", "can_refund", "can_view_reports",
                               "can_edit_price", "can_delete_bill",
                               "can_view_inventory", "can_view_customers",
                               "can_view_khata", "can_view_purchase",
                               "can_view_kitchen")}
        full["max_discount_percent"] = 100
        return full
    if branch is None:
        u = frappe.session.user
        if u and u != "Guest" and frappe.db.has_column("User", "custom_pos_outlet"):
            branch = (frappe.db.get_value(
                "User", u, "custom_pos_outlet") or "").strip() or None
    configs = sp._load_roles(branch)
    # restaurant waiter stored as salesman
    if key == "waiter" and key not in configs and "salesman" in configs:
        key = "salesman"
    return configs.get(key, {})


# ── Server-side permission enforcement ──────────────────────────────────────
def has_pos_permission(flag):
    """True if the LOGGED-IN user is allowed the given POS permission flag
    (e.g. 'can_refund'). Managers/Administrator always allowed. Used to enforce
    restricted actions on the BACKEND, not just hide them in the app."""
    u = frappe.session.user
    if u == "Administrator":
        return True
    roles = set(frappe.get_roles(u))
    pos_role = _pos_role_of(u)
    if "System Manager" in roles or pos_role in _MANAGER_KEYS:
        return True
    perms = _role_perms(pos_role or "cashier")
    return bool(perms.get(flag, 0))


def require_pos_permission(flag, label=None):
    """Throw PermissionError unless the logged-in user has the POS permission."""
    if not has_pos_permission(flag):
        frappe.throw(
            _("You are not allowed to {0}. Ask a manager.").format(label or flag),
            frappe.PermissionError,
        )


# ── Whitelisted endpoints ───────────────────────────────────────────────────
@frappe.whitelist()
def whoami_pos():
    """Identify the LOGGED-IN user's POS role + permissions + landing screen, so
    the app can show the right screens. Safe for any authenticated user."""
    u = frappe.session.user
    if not u or u == "Guest":
        frappe.throw(_("Not logged in"), frappe.AuthenticationError)
    roles = set(frappe.get_roles(u))
    pos_role = _pos_role_of(u)
    is_manager = "System Manager" in roles or pos_role in _MANAGER_KEYS
    is_owner = u == "Administrator" or "System Manager" in roles
    if not pos_role:
        pos_role = "manager" if is_manager else "cashier"
    display = "Manager" if is_manager else pos_role.title()
    if display == "Salesman":
        display = "Waiter"
    return {
        "email": u,
        "full_name": frappe.db.get_value("User", u, "full_name") or u,
        "role": display,
        "role_key": "manager" if is_manager else pos_role,
        "is_manager": is_manager,
        "is_owner": is_owner,
        "branch": _my_branch(u),
        "permissions": _role_perms("manager" if is_manager else pos_role),
        "home_route": _HOME_ROUTE.get("manager" if is_manager else pos_role, "tables"),
    }


@frappe.whitelist()
def list_staff_users():
    """All staff Users on this shop. Readable by any authenticated POS user so
    the roster still loads when a manager operates via PIN on another staff's
    device session (the Staff screen itself stays manager-gated in the app, and
    create/update/delete remain manager-only)."""
    u = frappe.session.user
    if not u or u == "Guest":
        frappe.throw(_("Not logged in"), frappe.AuthenticationError)
    _ensure_custom_field()
    has_outlet = frappe.db.has_column("User", "custom_pos_outlet")
    fields = ["name as email", "full_name", "enabled",
              "custom_pos_role as role"]
    if has_outlet:
        fields.append("custom_pos_outlet as outlet")
    users = frappe.get_all(
        "User",
        filters={"user_type": "System User", "enabled": 1,
                 "name": ["not in", ["Administrator", "Guest"]]},
        fields=fields,
        order_by="creation asc")
    # Scope to the active branch (multi-branch shops only). The MANAGER / shop
    # owner runs every branch, so they stay visible everywhere; every other
    # staff member shows ONLY on the branch they are assigned to. Untagged
    # non-managers appear only in the All-branches view (branch is None), where
    # a manager can assign them. Single-branch shops are never filtered.
    branch = _active_branch()
    multi_branch = frappe.db.count("Restaurant") > 1
    if branch and has_outlet and multi_branch:
        owner = _shop_owner()
        def _visible(row):
            if row.get("email") == owner:
                return True
            if (row.get("role") or "").strip().lower() in _MANAGER_KEYS:
                return True
            return (row.get("outlet") or "").strip() == branch
        users = [u for u in users if _visible(u)]
    return {"staff": users}


@frappe.whitelist()
def create_staff_user(full_name, email, password, role, outlet=None):
    """Create a staff login (manager-only)."""
    _require_manager()
    _ensure_custom_field()
    email = (email or "").strip().lower()
    role = (role or "").strip().lower()
    if not (full_name and email and password and role):
        frappe.throw(_("full_name, email, password and role are required"))
    if role in _MANAGER_KEYS and role != "manager":
        role = "manager"
    if role == "manager":
        _require_owner("create a manager")
    if frappe.db.exists("User", email):
        _br = (frappe.db.get_value("User", email, "custom_pos_outlet") or "").strip()
        _rl = (frappe.db.get_value("User", email, "custom_pos_role") or "staff")
        _where = " on branch '{0}'".format(_br) if _br else ""
        frappe.throw(_(
            "'{0}' is already a {1}{2}. A login email can only be used once "
            "across the whole business — use a different email for this branch, "
            "or move/remove that staff.").format(email, _rl, _where))

    parts = full_name.strip().split(" ", 1)
    user = frappe.new_doc("User")
    user.email = email
    user.first_name = parts[0]
    if len(parts) > 1:
        user.last_name = parts[1]
    user.enabled = 1
    user.user_type = "System User"
    user.send_welcome_email = 0
    user.custom_pos_role = role
    # Bind the staff to a branch: the one passed, else the manager's current
    # branch. Empty = all branches (manager was on the All-branches view).
    # Branch scope: a BRANCH manager may ONLY create staff on their own branch;
    # the OWNER may target any branch (the one passed, else their active branch).
    if frappe.db.has_column("User", "custom_pos_outlet"):
        if _is_owner():
            user.custom_pos_outlet = (outlet or "").strip() or (_active_branch() or "")
        else:
            _target = _my_branch()
            user.custom_pos_outlet = _target
    # Hide the Desk UI — the app is the staff member's only interface.
    for m in _all_modules():
        user.append("block_modules", {"module": m})
    user.flags.ignore_permissions = True
    user.insert(ignore_permissions=True)

    # Grant POS-operational roles (never System Manager).
    user.add_roles(*_operational_roles())

    from frappe.utils.password import update_password
    update_password(email, password)
    frappe.db.commit()
    return {"email": email, "full_name": full_name, "role": role}


@frappe.whitelist()
def update_staff_user(email, role=None, password=None, enabled=None, full_name=None, outlet=None):
    """Edit a staff login (manager-only)."""
    _require_manager()
    email = (email or "").strip().lower()
    if not frappe.db.exists("User", email):
        frappe.throw(_("Staff user not found"))
    _require_can_manage_target(email)
    if email == _shop_owner():
        # never demote/break the primary shop account from here
        if role is not None or enabled == 0:
            frappe.throw(_("The primary shop account can't be changed here"))
    user = frappe.get_doc("User", email)
    if full_name:
        parts = full_name.strip().split(" ", 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
    if role is not None:
        _new_role = (role or "").strip().lower()
        if _new_role == "manager":
            _require_owner("assign a manager")
        user.custom_pos_role = _new_role
    if outlet is not None and frappe.db.has_column("User", "custom_pos_outlet"):
        # Only the owner may move a staff to a DIFFERENT branch.
        user.custom_pos_outlet = (outlet or "").strip() if _is_owner() else _my_branch()
    if enabled is not None:
        user.enabled = 1 if str(enabled) in ("1", "true", "True") else 0
    user.flags.ignore_permissions = True
    user.save(ignore_permissions=True)
    if password:
        from frappe.utils.password import update_password
        update_password(email, password)
    frappe.db.commit()
    return {"email": email, "updated": True}


@frappe.whitelist()
def delete_staff_user(email):
    """Disable a staff login (manager-only). We disable rather than hard-delete to
    preserve the audit trail on their past orders."""
    _require_manager()
    email = (email or "").strip().lower()
    if email == _shop_owner():
        frappe.throw(_("The primary shop account can't be removed"))
    _require_can_manage_target(email)
    if not frappe.db.exists("User", email):
        return {"email": email, "removed": True}
    frappe.db.set_value("User", email, "enabled", 0)
    frappe.db.commit()
    return {"email": email, "removed": True}
