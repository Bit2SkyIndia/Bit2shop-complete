"""
Restaurant Demo Data Setup Script

Usage:
    bench --site [sitename] execute aidots_hospitality.restaurant_operations.setup.setup_demo_data.setup

    Or with custom parameters:
    bench --site [sitename] execute aidots_hospitality.restaurant_operations.setup.setup_demo_data.setup --kwargs "{'brand_name': 'MyRestaurant', 'company': 'My Company'}"
"""

import frappe
from frappe import _


# Default Configuration
DEFAULT_CONFIG = {
    "brand_name": "Aidots Cafe",
    "company": "Aidots",
    "branch": "AIDOTS BRANCH",
    "currency": "INR",
    "rooms": [
        {"name": "Main Hall", "description": "Main dining area", "tables": 2},
        {"name": "Garden Area", "description": "Outdoor seating", "tables": 2},
        {"name": "AC Section", "description": "Air conditioned section", "tables": 2},
        {"name": "Private Dining", "description": "Private dining rooms", "tables": 2},
    ],
    "table_capacity": 4,
    "item_groups": {
        "Food": ["Starters", "Main Course", "Sides"],
        "Beverages": ["Hot Beverages", "Cold Beverages"],
        "Desserts": ["Desserts"]
    }
}


def setup(
    brand_name=None,
    company=None,
    branch=None,
    currency=None,
    delete_existing=False
):
    """
    Main setup function to create demo data

    Args:
        brand_name: Restaurant brand name (default: "Aidots Cafe")
        company: Company name (default: "Aidots")
        branch: Branch name (default: "AIDOTS BRANCH")
        currency: Currency code (default: "INR")
        delete_existing: If True, deletes existing demo data first
    """

    config = DEFAULT_CONFIG.copy()
    if brand_name:
        config["brand_name"] = brand_name
    if company:
        config["company"] = company
    if branch:
        config["branch"] = branch
    if currency:
        config["currency"] = currency

    print(f"\n{'='*60}")
    print(f"  Restaurant Demo Data Setup")
    print(f"  Brand: {config['brand_name']}")
    print(f"  Company: {config['company']}")
    print(f"  Branch: {config['branch']}")
    print(f"{'='*60}\n")

    if delete_existing:
        print("Deleting existing demo data...")
        delete_demo_data(config)

    try:
        # Step 1: Create Order Types
        print("\n[1/9] Creating Order Types...")
        create_order_types()

        # Step 2: Create Item Groups
        print("\n[2/9] Creating Item Groups...")
        create_item_groups(config)

        # Step 3: Create Menu Courses
        print("\n[3/9] Creating Menu Courses...")
        create_menu_courses()

        # Step 4: Create Items
        print("\n[4/9] Creating Menu Items...")
        create_items(config)

        # Step 5: Create Restaurant
        print("\n[5/9] Creating Restaurant...")
        restaurant = create_restaurant(config)

        # Step 6: Create Rooms
        print("\n[6/9] Creating Restaurant Rooms...")
        rooms = create_rooms(config, restaurant)

        # Step 7: Create Tables
        print("\n[7/9] Creating Restaurant Tables...")
        create_tables(config, restaurant, rooms)

        # Step 8: Create Menu
        print("\n[8/9] Creating Restaurant Menu...")
        menu = create_menu(config, restaurant)

        # Step 9: Create Production Units
        print("\n[9/9] Creating Production Units...")
        create_production_units(config, restaurant)

        # Update Restaurant with Menu
        update_restaurant_menu(restaurant, menu, rooms)

        # Create POS Profile
        print("\n[Bonus] Creating POS Profile...")
        create_pos_profile(config, restaurant, rooms)

        frappe.db.commit()

        print(f"\n{'='*60}")
        print(f"  Setup Complete!")
        print(f"{'='*60}")
        print(f"\nCreated:")
        print(f"  - 4 Order Types")
        print(f"  - 6 Item Groups")
        print(f"  - 5 Menu Courses")
        print(f"  - 15 Menu Items")
        print(f"  - 1 Restaurant: {restaurant}")
        print(f"  - 4 Rooms with 8 Tables")
        print(f"  - 1 Menu with all items")
        print(f"  - 3 Production Units")
        print(f"  - 1 POS Profile")
        print(f"\nYou can now start using Restaurant Operations!")

    except Exception as e:
        frappe.db.rollback()
        print(f"\nError: {str(e)}")
        frappe.log_error(f"Demo Setup Error: {str(e)}")
        raise


def create_order_types():
    """Create default order types"""
    order_types = [
        {
            "order_type_name": "Dine In",
            "icon": "utensils",
            "is_default": 1,
            "requires_table": 1,
            "requires_customer": 1,
            "auto_generate_kot": 1
        },
        {
            "order_type_name": "Take Away",
            "icon": "shopping-bag",
            "requires_phone": 1,
            "requires_customer": 1,
            "auto_generate_kot": 1
        },
        {
            "order_type_name": "Delivery",
            "icon": "truck",
            "requires_address": 1,
            "requires_phone": 1,
            "requires_customer": 1,
            "auto_generate_kot": 1
        },
        {
            "order_type_name": "Aggregators",
            "icon": "globe",
            "requires_customer": 1,
            "auto_generate_kot": 1
        }
    ]

    for ot in order_types:
        if not frappe.db.exists("Order Type", ot["order_type_name"]):
            doc = frappe.get_doc({
                "doctype": "Order Type",
                **ot
            })
            doc.insert(ignore_permissions=True)
            print(f"    Created: {ot['order_type_name']}")
        else:
            print(f"    Exists: {ot['order_type_name']}")


def create_item_groups(config):
    """Create item groups for food items"""
    groups = {
        "Food": None,
        "Starters": "Food",
        "Main Course": "Food",
        "Sides": "Food",
        "Beverages": None,
        "Hot Beverages": "Beverages",
        "Cold Beverages": "Beverages",
        "Desserts": None
    }

    for group_name, parent in groups.items():
        if not frappe.db.exists("Item Group", group_name):
            doc = frappe.get_doc({
                "doctype": "Item Group",
                "item_group_name": group_name,
                "parent_item_group": parent or "All Item Groups",
                "is_group": 1 if group_name in ["Food", "Beverages"] else 0
            })
            doc.insert(ignore_permissions=True)
            print(f"    Created: {group_name}")
        else:
            print(f"    Exists: {group_name}")


def create_menu_courses():
    """Create menu courses"""
    courses = ["Starters", "Main Course", "Sides", "Beverages", "Desserts"]

    for course_name in courses:
        if not frappe.db.exists("Menu Course", course_name):
            doc = frappe.get_doc({
                "doctype": "Menu Course",
                "course": course_name
            })
            doc.insert(ignore_permissions=True)
            print(f"    Created: {course_name}")
        else:
            print(f"    Exists: {course_name}")


def create_items(config):
    """Create sample menu items"""
    items = [
        # Starters
        {"item_code": "STARTER-001", "item_name": "Spring Rolls", "item_group": "Starters", "rate": 150},
        {"item_code": "STARTER-002", "item_name": "Soup of the Day", "item_group": "Starters", "rate": 120},
        {"item_code": "STARTER-003", "item_name": "Garden Salad", "item_group": "Starters", "rate": 100},

        # Main Course
        {"item_code": "MAIN-001", "item_name": "Chicken Biryani", "item_group": "Main Course", "rate": 280},
        {"item_code": "MAIN-002", "item_name": "Margherita Pizza", "item_group": "Main Course", "rate": 320},
        {"item_code": "MAIN-003", "item_name": "Classic Burger", "item_group": "Main Course", "rate": 220},
        {"item_code": "MAIN-004", "item_name": "Pasta Alfredo", "item_group": "Main Course", "rate": 250},

        # Sides
        {"item_code": "SIDE-001", "item_name": "French Fries", "item_group": "Sides", "rate": 80},
        {"item_code": "SIDE-002", "item_name": "Garlic Bread", "item_group": "Sides", "rate": 90},

        # Beverages
        {"item_code": "BEV-001", "item_name": "Fresh Lime Soda", "item_group": "Cold Beverages", "rate": 60},
        {"item_code": "BEV-002", "item_name": "Mango Lassi", "item_group": "Cold Beverages", "rate": 80},
        {"item_code": "BEV-003", "item_name": "Hot Coffee", "item_group": "Hot Beverages", "rate": 70},
        {"item_code": "BEV-004", "item_name": "Masala Chai", "item_group": "Hot Beverages", "rate": 40},

        # Desserts
        {"item_code": "DESSERT-001", "item_name": "Chocolate Brownie", "item_group": "Desserts", "rate": 120},
        {"item_code": "DESSERT-002", "item_name": "Ice Cream Sundae", "item_group": "Desserts", "rate": 150},
    ]

    for item in items:
        if not frappe.db.exists("Item", item["item_code"]):
            doc = frappe.get_doc({
                "doctype": "Item",
                "item_code": item["item_code"],
                "item_name": item["item_name"],
                "item_group": item["item_group"],
                "stock_uom": "Nos",
                "is_stock_item": 0,
                "include_item_in_manufacturing": 0,
                "standard_rate": item["rate"],
                "description": item["item_name"]
            })
            doc.insert(ignore_permissions=True)
            print(f"    Created: {item['item_name']}")
        else:
            print(f"    Exists: {item['item_name']}")


def create_restaurant(config):
    """Create restaurant"""
    restaurant_name = config["brand_name"]

    if frappe.db.exists("Restaurant", restaurant_name):
        print(f"    Exists: {restaurant_name}")
        return restaurant_name

    doc = frappe.get_doc({
        "doctype": "Restaurant",
        "__newname": restaurant_name,
        "company": config["company"],
        "branch": config["branch"],
        "invoice_series_prefix": f"{config['brand_name'][:3].upper()}-INV-.YYYY.-",
        "is_active": 1,
        "default_currency": config["currency"]
    })
    doc.insert(ignore_permissions=True)
    print(f"    Created: {restaurant_name}")
    return restaurant_name


def create_rooms(config, restaurant):
    """Create restaurant rooms"""
    rooms = []

    for room_config in config["rooms"]:
        room_name = f"{restaurant} - {room_config['name']}"

        if frappe.db.exists("Restaurant Room", room_name):
            print(f"    Exists: {room_name}")
            rooms.append({"name": room_name, "tables": room_config["tables"]})
            continue

        doc = frappe.get_doc({
            "doctype": "Restaurant Room",
            "__newname": room_name,
            "branch": config["branch"],
            "room_type": "AC" if "AC" in room_config["name"] else "NON-AC"
        })
        doc.insert(ignore_permissions=True)
        print(f"    Created: {doc.name}")
        rooms.append({"name": doc.name, "tables": room_config["tables"]})

    return rooms


def create_tables(config, restaurant, rooms):
    """Create restaurant tables"""
    table_num = 1

    for room in rooms:
        for i in range(room["tables"]):
            table_name = f"{restaurant}-T{table_num:02d}"

            if frappe.db.exists("Restaurant Table", table_name):
                print(f"    Exists: {table_name}")
                table_num += 1
                continue

            doc = frappe.get_doc({
                "doctype": "Restaurant Table",
                "__newname": table_name,
                "restaurant": restaurant,
                "restaurant_room": room["name"],
                "no_of_seats": config["table_capacity"],
                "minimum_seating": 1
            })
            doc.insert(ignore_permissions=True)
            print(f"    Created: {doc.name}")
            table_num += 1


def create_menu(config, restaurant):
    """Create restaurant menu with items"""
    menu_name = f"{config['brand_name']} Menu"

    if frappe.db.exists("Restaurant Menu", menu_name):
        print(f"    Exists: {menu_name}")
        return menu_name

    # Get all items with their rates
    items = frappe.get_all(
        "Item",
        filters={"item_code": ["like", "STARTER-%"]},
        or_filters=[
            {"item_code": ["like", "MAIN-%"]},
            {"item_code": ["like", "SIDE-%"]},
            {"item_code": ["like", "BEV-%"]},
            {"item_code": ["like", "DESSERT-%"]}
        ],
        fields=["item_code", "item_name", "item_group", "standard_rate"]
    )

    # If no items found with OR filter, get them separately
    if not items:
        items = []
        for prefix in ["STARTER-", "MAIN-", "SIDE-", "BEV-", "DESSERT-"]:
            items.extend(frappe.get_all(
                "Item",
                filters={"item_code": ["like", f"{prefix}%"]},
                fields=["item_code", "item_name", "item_group", "standard_rate"]
            ))

    # Map item groups to courses
    group_to_course = {
        "Starters": "Starters",
        "Main Course": "Main Course",
        "Sides": "Sides",
        "Hot Beverages": "Beverages",
        "Cold Beverages": "Beverages",
        "Desserts": "Desserts"
    }

    menu_items = []
    for item in items:
        course = group_to_course.get(item.item_group, "Main Course")
        menu_items.append({
            "item": item.item_code,
            "item_name": item.item_name,
            "rate": item.standard_rate or 100,
            "course": course
        })

    doc = frappe.get_doc({
        "doctype": "Restaurant Menu",
        "__newname": menu_name,
        "branch": config["branch"],
        "enabled": 1,
        "items": menu_items
    })
    doc.insert(ignore_permissions=True)
    print(f"    Created: {menu_name} with {len(menu_items)} items")
    return menu_name


def create_production_units(config, restaurant):
    """Create production units (kitchen stations)"""
    units = [
        {
            "production_name": "Main Kitchen",
            "item_groups": ["Food", "Starters", "Main Course", "Sides"]
        },
        {
            "production_name": "Bar Counter",
            "item_groups": ["Beverages", "Hot Beverages", "Cold Beverages"]
        },
        {
            "production_name": "Dessert Station",
            "item_groups": ["Desserts"]
        }
    ]

    for unit in units:
        if frappe.db.exists("Production Unit", unit["production_name"]):
            print(f"    Exists: {unit['production_name']}")
            continue

        item_groups = []
        for group in unit["item_groups"]:
            if frappe.db.exists("Item Group", group):
                item_groups.append({"item_group": group})

        doc = frappe.get_doc({
            "doctype": "Production Unit",
            "production_name": unit["production_name"],
            "restaurant": restaurant,
            "item_groups": item_groups
        })
        doc.insert(ignore_permissions=True)
        print(f"    Created: {doc.name}")


def update_restaurant_menu(restaurant, menu, rooms):
    """Update restaurant with default menu and room"""
    doc = frappe.get_doc("Restaurant", restaurant)
    doc.active_menu = menu
    if rooms:
        doc.default_room = rooms[0]["name"]
    doc.save(ignore_permissions=True)
    print(f"    Updated Restaurant with menu: {menu}")


def create_pos_profile(config, restaurant, rooms):
    """Create POS Profile for restaurant"""
    profile_name = f"{config['brand_name']} POS"

    if frappe.db.exists("POS Profile", profile_name):
        print(f"    Exists: {profile_name}")
        return profile_name

    # Get warehouse
    warehouse = frappe.db.get_value(
        "Warehouse",
        {"company": config["company"], "is_group": 0},
        "name"
    )

    if not warehouse:
        warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")

    # Get income account
    income_account = frappe.db.get_value(
        "Account",
        {"company": config["company"], "account_type": "Income Account", "is_group": 0},
        "name"
    )

    # Get cost center
    cost_center = frappe.db.get_value(
        "Cost Center",
        {"company": config["company"], "is_group": 0},
        "name"
    )

    # Get default customer
    customer = frappe.db.get_value("Customer", {}, "name")
    if not customer:
        # Create a walk-in customer
        if not frappe.db.exists("Customer", "Walk-in Customer"):
            cust_doc = frappe.get_doc({
                "doctype": "Customer",
                "customer_name": "Walk-in Customer",
                "customer_type": "Individual",
                "customer_group": frappe.db.get_value("Customer Group", {}, "name"),
                "mobile_number": "0000000000"
            })
            cust_doc.insert(ignore_permissions=True)
            customer = cust_doc.name
        else:
            customer = "Walk-in Customer"

    doc = frappe.get_doc({
        "doctype": "POS Profile",
        "name": profile_name,
        "company": config["company"],
        "warehouse": warehouse,
        "income_account": income_account,
        "cost_center": cost_center,
        "write_off_account": income_account,
        "write_off_cost_center": cost_center,
        "customer": customer,
        "currency": config["currency"],
        "selling_price_list": frappe.db.get_value("Price List", {"selling": 1}, "name"),
        "custom_restaurant": restaurant,
        "custom_default_room": rooms[0]["name"] if rooms else None,
        "custom_enable_kot": 1,
        "custom_kot_naming_series": "KOT-.YYYY.-",
        "custom_cancel_kot_series": "CNCL-KOT-.YYYY.-",
        "payments": [
            {"mode_of_payment": "Cash", "default": 1}
        ]
    })

    # Get default order type
    default_order_type = frappe.db.get_value("Order Type", {"is_default": 1}, "name")
    if default_order_type:
        doc.custom_default_order_type = default_order_type

    doc.insert(ignore_permissions=True)
    print(f"    Created: {profile_name}")
    return profile_name


def delete_demo_data(config):
    """Delete existing demo data (use with caution!)"""
    restaurant_name = config["brand_name"]

    # Delete in reverse order of dependencies
    tables_to_delete = [
        ("POS Profile", {"custom_restaurant": restaurant_name}),
        ("KOT", {"restaurant": restaurant_name}),
        ("Restaurant Table", {"restaurant": restaurant_name}),
        ("Restaurant Room", {"restaurant": restaurant_name}),
        ("Restaurant Menu", {"restaurant": restaurant_name}),
        ("Restaurant", {"name": restaurant_name}),
        ("Production Unit", {"branch": config["branch"]}),
    ]

    for doctype, filters in tables_to_delete:
        try:
            docs = frappe.get_all(doctype, filters=filters)
            for d in docs:
                frappe.delete_doc(doctype, d.name, force=True)
                print(f"    Deleted {doctype}: {d.name}")
        except Exception as e:
            print(f"    Error deleting {doctype}: {str(e)}")

    frappe.db.commit()


# Allow running from command line
if __name__ == "__main__":
    setup()
