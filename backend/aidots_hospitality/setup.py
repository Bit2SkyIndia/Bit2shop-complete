"""
Setup script for AIDOTS Hospitality
Creates roles and permissions after app installation
"""

import frappe


def after_install():
    """Called after app is installed"""
    create_restaurant_roles()
    setup_role_permissions()
    frappe.db.commit()


def create_restaurant_roles():
    """Create custom restaurant roles"""
    roles = [
        {
            "doctype": "Role",
            "role_name": "Kitchen User",
            "desk_access": 1,
            "is_custom": 1,
        },
        {
            "doctype": "Role",
            "role_name": "Restaurant Cashier",
            "desk_access": 1,
            "is_custom": 1,
        },
    ]

    for role in roles:
        if not frappe.db.exists("Role", role["role_name"]):
            doc = frappe.get_doc(role)
            doc.insert(ignore_permissions=True)
            print(f"Created role: {role['role_name']}")


def setup_role_permissions():
    """Setup permissions for restaurant roles"""

    # Kitchen User permissions - KOT focused
    kitchen_user_perms = [
        {
            "doctype": "KOT",
            "role": "Kitchen User",
            "permlevel": 0,
            "read": 1,
            "write": 1,
            "create": 0,
            "delete": 0,
            "submit": 1,
            "cancel": 0,
            "email": 0,
            "print": 1,
            "report": 1,
            "select": 1,
        },
        {
            "doctype": "Restaurant Order",
            "role": "Kitchen User",
            "permlevel": 0,
            "read": 1,
            "write": 0,
            "create": 0,
            "delete": 0,
            "email": 0,
            "print": 1,
            "report": 1,
            "select": 1,
        },
        {
            "doctype": "Restaurant Table",
            "role": "Kitchen User",
            "permlevel": 0,
            "read": 1,
            "write": 0,
            "create": 0,
            "delete": 0,
            "select": 1,
        },
    ]

    # Restaurant Cashier permissions - Orders and Payment focused
    cashier_perms = [
        {
            "doctype": "Restaurant Order",
            "role": "Restaurant Cashier",
            "permlevel": 0,
            "read": 1,
            "write": 1,
            "create": 0,
            "delete": 0,
            "submit": 1,
            "cancel": 0,
            "email": 1,
            "print": 1,
            "report": 1,
            "select": 1,
        },
        {
            "doctype": "KOT",
            "role": "Restaurant Cashier",
            "permlevel": 0,
            "read": 1,
            "write": 0,
            "create": 0,
            "delete": 0,
            "print": 1,
            "report": 1,
            "select": 1,
        },
        {
            "doctype": "Restaurant Table",
            "role": "Restaurant Cashier",
            "permlevel": 0,
            "read": 1,
            "write": 1,
            "create": 0,
            "delete": 0,
            "select": 1,
        },
        {
            "doctype": "Restaurant Menu",
            "role": "Restaurant Cashier",
            "permlevel": 0,
            "read": 1,
            "write": 0,
            "create": 0,
            "delete": 0,
            "select": 1,
        },
    ]

    all_perms = kitchen_user_perms + cashier_perms

    for perm in all_perms:
        add_permission_if_not_exists(perm)


def add_permission_if_not_exists(perm):
    """Add permission to doctype if it doesn't exist"""
    doctype = perm.pop("doctype")
    role = perm["role"]

    # Check if permission already exists
    existing = frappe.db.exists(
        "Custom DocPerm",
        {"parent": doctype, "role": role, "permlevel": perm.get("permlevel", 0)},
    )

    if not existing:
        # Add to DocType's permissions
        try:
            doc = frappe.get_doc("DocType", doctype)
            doc.append("permissions", perm)
            doc.save(ignore_permissions=True)
            print(f"Added {role} permission to {doctype}")
        except Exception as e:
            # If can't modify DocType directly, create Custom DocPerm
            try:
                custom_perm = frappe.get_doc(
                    {
                        "doctype": "Custom DocPerm",
                        "parent": doctype,
                        **perm,
                    }
                )
                custom_perm.insert(ignore_permissions=True)
                print(f"Added custom {role} permission to {doctype}")
            except Exception as e2:
                print(f"Could not add permission for {role} on {doctype}: {e2}")
