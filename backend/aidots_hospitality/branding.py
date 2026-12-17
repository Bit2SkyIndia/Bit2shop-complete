import frappe


def override_help_menu(bootinfo):
    """Replace default Frappe branding with Bit2Shop."""
    # Override the navbar logo
    bootinfo.app_logo_url = "/assets/aidots_hospitality/images/easypos-logo.svg"

    navbar = bootinfo.get("navbar_settings")
    if not navbar:
        return

    help_dropdown = navbar.get("help_dropdown") or []

    # Hide all default Frappe help items
    frappe_labels = {
        "Documentation",
        "User Forum",
        "Frappe School",
        "Report an Issue",
        "About",
        "Keyboard Shortcuts",
        "Frappe Support",
    }

    for item in help_dropdown:
        label = getattr(item, "item_label", "") or item.get("item_label", "")
        if label in frappe_labels:
            item.hidden = 1

    # Add Bit2Shop branded items
    easypos_items = [
        frappe._dict(
            item_label="Bit2Shop Documentation",
            item_type="Route",
            route="https://docs.easypos.in",
            is_standard=0,
            hidden=0,
        ),
        frappe._dict(
            item_label="Bit2Shop Support",
            item_type="Route",
            route="https://support.easypos.in",
            is_standard=0,
            hidden=0,
        ),
        frappe._dict(
            item_label="About Bit2Shop",
            item_type="Action",
            action="frappe.ui.misc.show_about()",
            is_standard=0,
            hidden=0,
        ),
        frappe._dict(
            item_label="Keyboard Shortcuts",
            item_type="Action",
            action="frappe.ui.keys.show_keyboard_shortcut_dialog()",
            is_standard=0,
            hidden=0,
        ),
    ]

    help_dropdown.extend(easypos_items)
