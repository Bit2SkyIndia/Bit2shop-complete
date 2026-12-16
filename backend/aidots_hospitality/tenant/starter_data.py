"""Starter catalogs seeded into a new shop based on the chosen Business Type.

Each catalog: categories (Item Groups), brands, and items. Item tuple is
(item_name, category, brand_or_None, selling_rate, opening_stock).
`other` is intentionally empty — the owner adds their own products.
Prices are indicative INR values; owners can edit them in the catalog step.
"""

_ELECTRONIC = {
    "categories": ["Lighting", "Fans", "Switches & Sockets", "Wires & Cables",
                   "Batteries", "Tools", "Accessories"],
    "brands": ["Philips", "Havells", "Bajaj", "Anchor", "Syska"],
    "items": [
        ("LED Bulb 9W", "Lighting", "Philips", 120, 40),
        ("LED Tube Light 20W", "Lighting", "Syska", 350, 25),
        ("Ceiling Fan 1200mm", "Fans", "Bajaj", 1800, 10),
        ("Exhaust Fan 150mm", "Fans", "Havells", 900, 10),
        ("Modular Switch 6A", "Switches & Sockets", "Anchor", 60, 60),
        ("3-Pin Socket 16A", "Switches & Sockets", "Anchor", 90, 40),
        ("MCB 32A", "Switches & Sockets", "Havells", 180, 25),
        ("Copper Wire 1.5sqmm (90m)", "Wires & Cables", "Havells", 1200, 15),
        ("Extension Board 4 Socket", "Accessories", "Bajaj", 300, 20),
        ("AA Battery (4 pcs)", "Batteries", "Philips", 80, 50),
        ("9V Battery", "Batteries", "Philips", 60, 30),
        ("Insulation Tape", "Accessories", "Anchor", 20, 80),
        ("Screwdriver Set", "Tools", "Bajaj", 250, 15),
        ("Ceiling Rose", "Accessories", "Anchor", 25, 40),
    ],
}

_ELECTRICAL = {
    "categories": ["Wires & Cables", "Switches & Sockets", "MCB & DB",
                   "Lighting", "Holders & Fittings", "Fans"],
    "brands": ["Havells", "Anchor", "Polycab", "Finolex", "Legrand"],
    "items": [
        ("Copper Wire 1.5sqmm (90m)", "Wires & Cables", "Finolex", 1200, 15),
        ("House Wire 2.5sqmm (90m)", "Wires & Cables", "Polycab", 1500, 15),
        ("Modular Switch 6A", "Switches & Sockets", "Anchor", 60, 60),
        ("16A Socket", "Switches & Sockets", "Anchor", 90, 40),
        ("MCB 32A SP", "MCB & DB", "Havells", 180, 30),
        ("MCB 63A DP", "MCB & DB", "Havells", 350, 15),
        ("Distribution Box 8-Way", "MCB & DB", "Havells", 900, 10),
        ("LED Bulb 9W", "Lighting", "Havells", 110, 40),
        ("Batten Holder", "Holders & Fittings", "Anchor", 25, 50),
        ("Ceiling Rose", "Holders & Fittings", "Anchor", 20, 50),
        ("PVC Conduit Pipe 20mm", "Wires & Cables", "Polycab", 60, 40),
        ("Bell Push Switch", "Switches & Sockets", "Anchor", 45, 30),
        ("Changeover Switch 32A", "Switches & Sockets", "Havells", 400, 10),
        ("Insulation Tape", "Holders & Fittings", "Anchor", 20, 80),
    ],
}

_MOBILE = {
    "categories": ["Chargers & Cables", "Audio", "Power Banks",
                   "Covers & Guards", "Memory & Storage", "Accessories"],
    "brands": ["Samsung", "boAt", "Ambrane", "SanDisk", "Realme"],
    "items": [
        ("Fast Charger 20W", "Chargers & Cables", "boAt", 499, 20),
        ("USB-C Cable", "Chargers & Cables", "boAt", 199, 40),
        ("Wired Earphones", "Audio", "boAt", 399, 30),
        ("TWS Earbuds", "Audio", "boAt", 1299, 15),
        ("Bluetooth Speaker", "Audio", "boAt", 1499, 10),
        ("Power Bank 10000mAh", "Power Banks", "Ambrane", 999, 20),
        ("Phone Cover", "Covers & Guards", None, 199, 50),
        ("Tempered Glass", "Covers & Guards", None, 149, 60),
        ("Memory Card 64GB", "Memory & Storage", "SanDisk", 599, 25),
        ("OTG Adapter", "Accessories", None, 99, 40),
        ("Car Charger", "Chargers & Cables", "Ambrane", 349, 20),
        ("Selfie Stick", "Accessories", None, 299, 15),
    ],
}

_CLOTHING = {
    "categories": ["Men's Wear", "Women's Wear", "Kids Wear", "Innerwear",
                   "Winter Wear"],
    "brands": ["Peter England", "Levi's", "Allen Solly", "Jockey",
               "Van Heusen"],
    "items": [
        ("Men's T-Shirt", "Men's Wear", None, 499, 30),
        ("Men's Formal Shirt", "Men's Wear", "Peter England", 899, 20),
        ("Men's Jeans", "Men's Wear", "Levi's", 1499, 15),
        ("Women's Kurti", "Women's Wear", None, 699, 25),
        ("Women's Saree", "Women's Wear", None, 1200, 15),
        ("Women's Leggings", "Women's Wear", None, 399, 30),
        ("Kids T-Shirt", "Kids Wear", None, 299, 30),
        ("Kids Frock", "Kids Wear", None, 499, 20),
        ("Men's Innerwear", "Innerwear", "Jockey", 299, 40),
        ("Sweater", "Winter Wear", None, 899, 15),
        ("Jacket", "Winter Wear", None, 1599, 10),
        ("Socks (pair)", "Innerwear", None, 99, 60),
    ],
}

_FOOTWEAR = {
    "categories": ["Men's Footwear", "Women's Footwear", "Kids Footwear",
                   "Sports Shoes", "Slippers"],
    "brands": ["Bata", "Sparx", "Campus", "Relaxo", "Puma"],
    "items": [
        ("Men's Formal Shoes", "Men's Footwear", "Bata", 1299, 15),
        ("Men's Casual Shoes", "Men's Footwear", "Sparx", 899, 20),
        ("Sports Shoes", "Sports Shoes", "Campus", 1499, 15),
        ("Sneakers", "Sports Shoes", "Puma", 2499, 10),
        ("Women's Sandals", "Women's Footwear", "Bata", 799, 20),
        ("Women's Heels", "Women's Footwear", None, 999, 15),
        ("Bellies", "Women's Footwear", None, 499, 20),
        ("Kids Shoes", "Kids Footwear", None, 599, 20),
        ("School Shoes", "Kids Footwear", "Bata", 699, 25),
        ("Slippers", "Slippers", "Relaxo", 299, 40),
        ("Flip Flops", "Slippers", "Relaxo", 199, 50),
        ("Sports Sandals", "Sports Shoes", "Sparx", 599, 20),
    ],
}

_HARDWARE = {
    "categories": ["Tools", "Fasteners", "Locks & Hinges", "Plumbing",
                   "Adhesives", "Safety"],
    "brands": ["Bosch", "Taparia", "Godrej", "Fevicol", "Freemans"],
    "items": [
        ("Hammer", "Tools", "Taparia", 250, 20),
        ("Screwdriver Set", "Tools", "Taparia", 350, 20),
        ("Pliers", "Tools", "Taparia", 300, 20),
        ("Measuring Tape 5m", "Tools", "Freemans", 150, 30),
        ("Drill Machine", "Tools", "Bosch", 2499, 8),
        ("Hacksaw", "Tools", "Taparia", 220, 15),
        ("Door Lock", "Locks & Hinges", "Godrej", 599, 20),
        ("Hinges (pair)", "Locks & Hinges", None, 80, 40),
        ("Screws (100 pcs)", "Fasteners", None, 120, 50),
        ("Nuts & Bolts Set", "Fasteners", None, 150, 40),
        ("Fevicol 200g", "Adhesives", "Fevicol", 90, 40),
        ("Safety Gloves", "Safety", None, 150, 30),
    ],
}

_STATIONERY = {
    "categories": ["Writing", "Notebooks & Paper", "Art & Craft",
                   "Office Supplies", "School Supplies"],
    "brands": ["Classmate", "Reynolds", "Camlin", "Faber-Castell", "Cello"],
    "items": [
        ("Notebook 200 pages", "Notebooks & Paper", "Classmate", 60, 60),
        ("A4 Paper Ream", "Notebooks & Paper", None, 350, 20),
        ("Ball Pen (5 pcs)", "Writing", "Reynolds", 50, 60),
        ("Gel Pen", "Writing", "Cello", 20, 80),
        ("Pencil Box (12)", "Writing", None, 60, 40),
        ("Eraser & Sharpener Set", "School Supplies", None, 30, 60),
        ("Color Pencils", "Art & Craft", "Faber-Castell", 120, 30),
        ("Sketch Pens", "Art & Craft", "Camlin", 90, 30),
        ("Geometry Box", "School Supplies", "Camlin", 130, 25),
        ("Stapler", "Office Supplies", None, 150, 25),
        ("Glue Stick", "Office Supplies", None, 40, 50),
        ("Sticky Notes", "Office Supplies", None, 50, 40),
    ],
}

_COSMETICS = {
    "categories": ["Skin Care", "Hair Care", "Makeup", "Fragrances",
                   "Personal Care"],
    "brands": ["Lakme", "L'Oreal", "Maybelline", "Nivea", "Himalaya"],
    "items": [
        ("Face Cream", "Skin Care", "Nivea", 199, 30),
        ("Face Wash", "Skin Care", "Himalaya", 120, 40),
        ("Sunscreen SPF50", "Skin Care", "Lakme", 299, 20),
        ("Moisturizer", "Skin Care", "Nivea", 180, 30),
        ("Shampoo 340ml", "Hair Care", "L'Oreal", 250, 30),
        ("Hair Oil 200ml", "Hair Care", "Himalaya", 120, 40),
        ("Lipstick", "Makeup", "Lakme", 299, 25),
        ("Kajal", "Makeup", "Lakme", 199, 30),
        ("Foundation", "Makeup", "Maybelline", 399, 20),
        ("Compact Powder", "Makeup", "Lakme", 350, 20),
        ("Nail Polish", "Makeup", "Maybelline", 149, 30),
        ("Perfume", "Fragrances", None, 499, 15),
    ],
}

_FURNITURE = {
    "categories": ["Seating", "Tables", "Storage", "Beds & Mattresses",
                   "Home Decor"],
    "brands": ["Nilkamal", "Godrej Interio", "Sleepwell", "Cello", "Supreme"],
    "items": [
        ("Plastic Chair", "Seating", "Nilkamal", 699, 20),
        ("Office Chair", "Seating", None, 3499, 8),
        ("Wooden Stool", "Seating", None, 599, 15),
        ("Dining Chair", "Seating", None, 1299, 12),
        ("Plastic Table", "Tables", "Nilkamal", 999, 15),
        ("Center Table", "Tables", None, 2499, 6),
        ("Bookshelf", "Storage", None, 2999, 6),
        ("Shoe Rack", "Storage", None, 1499, 10),
        ("Wardrobe 2-Door", "Storage", "Godrej Interio", 9999, 3),
        ("Storage Box", "Storage", "Cello", 499, 20),
        ("Single Bed", "Beds & Mattresses", None, 6999, 4),
        ("Mattress Single", "Beds & Mattresses", "Sleepwell", 3999, 6),
    ],
}

_HOME_APPLIANCES = {
    "categories": ["Kitchen Appliances", "Cooling & Heating", "Laundry & Iron",
                   "Small Appliances", "Water"],
    "brands": ["Bajaj", "Philips", "Prestige", "Havells", "Crompton"],
    "items": [
        ("Mixer Grinder", "Kitchen Appliances", "Bajaj", 2499, 10),
        ("Electric Kettle", "Kitchen Appliances", "Prestige", 999, 15),
        ("Induction Cooktop", "Kitchen Appliances", "Prestige", 1999, 10),
        ("Toaster", "Kitchen Appliances", "Bajaj", 1299, 10),
        ("Hand Blender", "Small Appliances", "Philips", 1499, 10),
        ("Iron", "Laundry & Iron", "Philips", 899, 15),
        ("Ceiling Fan", "Cooling & Heating", "Crompton", 1600, 15),
        ("Table Fan", "Cooling & Heating", "Bajaj", 1200, 12),
        ("Room Heater", "Cooling & Heating", "Bajaj", 1399, 10),
        ("Air Cooler", "Cooling & Heating", "Bajaj", 6499, 5),
        ("Water Purifier", "Water", None, 6999, 4),
        ("Geyser 15L", "Water", "Havells", 5999, 5),
    ],
}

_KITCHEN = {
    "categories": ["Cookware", "Storage", "Dinnerware", "Tools",
                   "Gas & Stove"],
    "brands": ["Prestige", "Hawkins", "Cello", "Milton", "Pigeon"],
    "items": [
        ("Pressure Cooker 3L", "Cookware", "Hawkins", 1299, 15),
        ("Non-stick Kadai", "Cookware", "Prestige", 799, 15),
        ("Frying Pan", "Cookware", "Prestige", 599, 20),
        ("Steel Plates (6)", "Dinnerware", None, 499, 20),
        ("Steel Tumblers (6)", "Dinnerware", None, 299, 25),
        ("Casserole", "Storage", "Milton", 599, 15),
        ("Water Bottle", "Storage", "Milton", 249, 40),
        ("Lunch Box", "Storage", "Cello", 349, 25),
        ("Storage Containers Set", "Storage", "Cello", 499, 20),
        ("Gas Stove 2-Burner", "Gas & Stove", "Pigeon", 1999, 10),
        ("Kitchen Knife Set", "Tools", None, 399, 20),
        ("Chopping Board", "Tools", None, 199, 30),
    ],
}

_GIFT_TOYS = {
    "categories": ["Soft Toys", "Educational Toys", "Games", "Gift Items",
                   "Party Supplies"],
    "brands": ["Funskool", "Hasbro", "Mattel", "Hallmark", "Lego"],
    "items": [
        ("Teddy Bear", "Soft Toys", None, 499, 20),
        ("Doll", "Soft Toys", None, 399, 20),
        ("Remote Car", "Games", None, 799, 15),
        ("Toy Train", "Games", None, 899, 10),
        ("Building Blocks", "Educational Toys", "Funskool", 599, 15),
        ("Puzzle", "Educational Toys", None, 199, 25),
        ("Board Game", "Games", "Hasbro", 699, 12),
        ("Playing Cards", "Games", None, 60, 40),
        ("Gift Box", "Gift Items", None, 149, 40),
        ("Greeting Card", "Gift Items", "Hallmark", 50, 60),
        ("Balloons (pack)", "Party Supplies", None, 99, 50),
        ("Return Gift Set", "Party Supplies", None, 299, 20),
    ],
}

_SPORTS = {
    "categories": ["Cricket", "Fitness", "Team Sports", "Racket Sports",
                   "Accessories"],
    "brands": ["SG", "SS", "Nivia", "Cosco", "Yonex"],
    "items": [
        ("Cricket Bat", "Cricket", "SG", 1499, 12),
        ("Cricket Ball", "Cricket", "SG", 299, 30),
        ("Football", "Team Sports", "Nivia", 599, 20),
        ("Volleyball", "Team Sports", "Cosco", 499, 15),
        ("Badminton Racket", "Racket Sports", "Yonex", 899, 15),
        ("Shuttlecock (pack)", "Racket Sports", "Yonex", 299, 25),
        ("Table Tennis Set", "Racket Sports", "Cosco", 699, 12),
        ("Skipping Rope", "Fitness", "Cosco", 199, 30),
        ("Dumbbells 5kg (pair)", "Fitness", None, 899, 10),
        ("Yoga Mat", "Fitness", None, 499, 20),
        ("Sports Water Bottle", "Accessories", None, 199, 40),
        ("Gym Gloves", "Accessories", None, 299, 20),
    ],
}

_COMPUTER = {
    "categories": ["Peripherals", "Storage", "Networking", "Audio",
                   "Accessories"],
    "brands": ["HP", "Dell", "Logitech", "Seagate", "TP-Link"],
    "items": [
        ("Wireless Mouse", "Peripherals", "Logitech", 599, 25),
        ("Keyboard", "Peripherals", "Logitech", 799, 20),
        ("Webcam", "Peripherals", "Logitech", 1999, 10),
        ("USB Pen Drive 32GB", "Storage", "SanDisk", 399, 40),
        ("External HDD 1TB", "Storage", "Seagate", 3999, 10),
        ("WiFi Router", "Networking", "TP-Link", 1499, 12),
        ("HDMI Cable", "Accessories", None, 299, 30),
        ("USB Hub", "Accessories", None, 499, 20),
        ("Laptop Bag", "Accessories", None, 699, 20),
        ("Laptop Cooling Pad", "Accessories", None, 899, 12),
        ("Headset", "Audio", "Logitech", 1299, 12),
        ("Power Extension", "Accessories", None, 399, 25),
    ],
}

_AUTOMOBILE = {
    "categories": ["Engine Parts", "Electricals", "Filters & Oils",
                   "Tyres & Tubes", "Accessories"],
    "brands": ["Bosch", "Exide", "Amaron", "MRF", "Castrol"],
    "items": [
        ("Engine Oil 1L", "Filters & Oils", "Castrol", 450, 25),
        ("Air Filter", "Filters & Oils", "Bosch", 350, 20),
        ("Oil Filter", "Filters & Oils", "Bosch", 250, 25),
        ("Spark Plug", "Engine Parts", "Bosch", 180, 40),
        ("Brake Pad Set", "Engine Parts", "Bosch", 799, 15),
        ("Car Battery 35Ah", "Electricals", "Exide", 4500, 8),
        ("Bike Battery", "Electricals", "Amaron", 1400, 12),
        ("Headlight Bulb", "Electricals", "Philips", 250, 30),
        ("Horn", "Electricals", None, 399, 15),
        ("Wiper Blade", "Accessories", "Bosch", 350, 20),
        ("Tyre Tube", "Tyres & Tubes", "MRF", 450, 20),
        ("Seat Cover Set", "Accessories", None, 1499, 8),
    ],
}

_BUILDING = {
    "categories": ["Cement & Concrete", "Steel & TMT", "Bricks & Blocks",
                   "Sand & Aggregate", "Fittings"],
    "brands": ["UltraTech", "ACC", "Ambuja", "TATA", "Birla"],
    "items": [
        ("Cement Bag 50kg", "Cement & Concrete", "UltraTech", 400, 50),
        ("White Cement 5kg", "Cement & Concrete", "Birla", 250, 25),
        ("TMT Bar 8mm", "Steel & TMT", "TATA", 550, 40),
        ("TMT Bar 12mm", "Steel & TMT", "TATA", 750, 30),
        ("Binding Wire (kg)", "Steel & TMT", None, 90, 40),
        ("Red Bricks (100)", "Bricks & Blocks", None, 800, 20),
        ("Cement Blocks", "Bricks & Blocks", None, 45, 100),
        ("River Sand (unit)", "Sand & Aggregate", None, 60, 50),
        ("Aggregate 20mm (unit)", "Sand & Aggregate", None, 55, 50),
        ("Wall Putty 20kg", "Fittings", "Birla", 650, 20),
        ("PVC Pipe 4inch", "Fittings", None, 350, 30),
        ("Gravel (unit)", "Sand & Aggregate", None, 50, 40),
    ],
}

_PAINT_PLUMBING = {
    "categories": ["Paints", "Primers & Putty", "Brushes & Rollers",
                   "Pipes & Fittings", "Bathroom"],
    "brands": ["Asian Paints", "Berger", "Nerolac", "Supreme", "Astral"],
    "items": [
        ("Emulsion Paint 1L", "Paints", "Asian Paints", 350, 30),
        ("Enamel Paint 1L", "Paints", "Berger", 300, 25),
        ("Primer 1L", "Primers & Putty", "Asian Paints", 250, 25),
        ("Wall Putty 20kg", "Primers & Putty", "Birla", 650, 20),
        ("Paint Brush Set", "Brushes & Rollers", None, 150, 40),
        ("Paint Roller", "Brushes & Rollers", None, 120, 30),
        ("PVC Pipe 1inch", "Pipes & Fittings", "Supreme", 180, 40),
        ("Pipe Elbow", "Pipes & Fittings", "Astral", 25, 100),
        ("PVC Solvent", "Pipes & Fittings", "Astral", 90, 40),
        ("Water Tap", "Bathroom", None, 299, 30),
        ("Wash Basin", "Bathroom", None, 899, 10),
        ("Bath Fittings Set", "Bathroom", None, 799, 12),
    ],
}

_BAKERY = {
    "categories": ["Breads", "Cakes & Pastries", "Biscuits & Cookies",
                   "Snacks", "Beverages"],
    "brands": ["Britannia", "Modern", "Amul", "Parle", "Cadbury"],
    "items": [
        ("Bread Loaf", "Breads", "Britannia", 40, 40),
        ("Bun (pack)", "Breads", "Modern", 30, 40),
        ("Rusk 200g", "Breads", "Britannia", 45, 40),
        ("Cake 500g", "Cakes & Pastries", None, 350, 15),
        ("Pastry", "Cakes & Pastries", None, 50, 40),
        ("Muffin", "Cakes & Pastries", None, 30, 40),
        ("Cream Roll", "Cakes & Pastries", None, 25, 50),
        ("Cookies 200g", "Biscuits & Cookies", "Britannia", 60, 40),
        ("Puff", "Snacks", None, 25, 50),
        ("Chocolate Bar", "Snacks", "Cadbury", 40, 60),
        ("Cold Drink", "Beverages", None, 40, 60),
        ("Butter 100g", "Snacks", "Amul", 55, 25),
    ],
}

_GROCERY = {
    "categories": ["Rice & Grains", "Pulses & Dals", "Oil & Ghee", "Spices",
                   "Snacks", "Beverages", "Dairy"],
    "brands": ["Tata", "Amul", "Fortune", "Nestle", "Britannia", "Parle"],
    "items": [
        ("Basmati Rice 1kg", "Rice & Grains", "Tata", 120, 40),
        ("Sugar 1kg", "Rice & Grains", "Tata", 45, 50),
        ("Toor Dal 1kg", "Pulses & Dals", "Tata", 140, 30),
        ("Cooking Oil 1L", "Oil & Ghee", "Fortune", 150, 30),
        ("Ghee 500ml", "Oil & Ghee", "Amul", 320, 15),
        ("Salt 1kg", "Spices", "Tata", 25, 60),
        ("Turmeric Powder 100g", "Spices", "Tata", 40, 40),
        ("Tea 250g", "Beverages", "Tata", 130, 30),
        ("Instant Coffee 50g", "Beverages", "Nestle", 180, 20),
        ("Milk 500ml", "Dairy", "Amul", 30, 50),
        ("Butter 100g", "Dairy", "Amul", 55, 25),
        ("Marie Biscuits", "Snacks", "Britannia", 30, 60),
        ("Namkeen 200g", "Snacks", "Parle", 45, 40),
        ("Maggi Noodles", "Snacks", "Nestle", 14, 80),
    ],
}

_GENERAL = {
    "categories": ["Personal Care", "Cleaning", "Stationery", "Household",
                   "Snacks"],
    "brands": ["Colgate", "Dettol", "Surf Excel", "Parle", "Lux"],
    "items": [
        ("Toothpaste 100g", "Personal Care", "Colgate", 55, 40),
        ("Bath Soap", "Personal Care", "Lux", 40, 60),
        ("Handwash 200ml", "Personal Care", "Dettol", 90, 25),
        ("Detergent Powder 1kg", "Cleaning", "Surf Excel", 120, 30),
        ("Dishwash Bar", "Cleaning", None, 20, 60),
        ("Floor Cleaner 500ml", "Cleaning", "Dettol", 95, 20),
        ("Notebook 200 pages", "Stationery", None, 60, 40),
        ("Ball Pen (5 pcs)", "Stationery", None, 50, 50),
        ("Broom", "Household", None, 80, 20),
        ("Bucket 15L", "Household", None, 180, 15),
        ("Parle-G Biscuits", "Snacks", "Parle", 10, 100),
        ("Potato Chips 50g", "Snacks", None, 20, 60),
    ],
}

_CATALOGS = {
    "electronic": _ELECTRONIC,
    "electrical": _ELECTRICAL,
    "mobile": _MOBILE,
    "clothing": _CLOTHING,
    "footwear": _FOOTWEAR,
    "hardware": _HARDWARE,
    "stationery": _STATIONERY,
    "cosmetics": _COSMETICS,
    "furniture": _FURNITURE,
    "home_appliances": _HOME_APPLIANCES,
    "kitchen": _KITCHEN,
    "gift_toys": _GIFT_TOYS,
    "sports": _SPORTS,
    "computer": _COMPUTER,
    "automobile": _AUTOMOBILE,
    "building": _BUILDING,
    "paint_plumbing": _PAINT_PLUMBING,
    "bakery": _BAKERY,
    "grocery": _GROCERY,
    "general_store": _GENERAL,
    "ice_cream": {"categories": [], "brands": [], "items": []},
    "other": {"categories": [], "brands": [], "items": []},
}


def get_starter_data(business_type):
    """Return the starter catalog for a business type (empty for unknown/other)."""
    key = (business_type or "").strip().lower()
    return _CATALOGS.get(key, _CATALOGS["other"])

# ---------------------------------------------------------------------------
# RESTAURANT starter catalogs. Same shape as the retail catalogs (items are
# 5-tuples: name, category, brand, rate, stock). For restaurants "categories"
# are MENU COURSES and items are dishes. Provisioning turns these into Menu
# Courses + a Restaurant Menu + Menu Items (see tenant/shop_in_site.py). Keys
# here are the restaurant business types offered on the registration form when
# the app is in Restaurant mode.
# ---------------------------------------------------------------------------
_RESTAURANT = {
    "categories": ["Starters", "Main Course", "Breads & Rice", "Desserts",
                   "Beverages"],
    "brands": [],
    "items": [
        ("Tomato Soup", "Starters", "", 70, 0),
        ("Veg Spring Roll", "Starters", "", 120, 0),
        ("Paneer Tikka", "Starters", "", 180, 0),
        ("Chicken 65", "Starters", "", 200, 0),
        ("Paneer Butter Masala", "Main Course", "", 240, 0),
        ("Dal Tadka", "Main Course", "", 160, 0),
        ("Veg Biryani", "Main Course", "", 200, 0),
        ("Butter Chicken", "Main Course", "", 280, 0),
        ("Butter Naan", "Breads & Rice", "", 40, 0),
        ("Tandoori Roti", "Breads & Rice", "", 25, 0),
        ("Jeera Rice", "Breads & Rice", "", 120, 0),
        ("Gulab Jamun", "Desserts", "", 80, 0),
        ("Ice Cream", "Desserts", "", 90, 0),
        ("Masala Chai", "Beverages", "", 30, 0),
        ("Fresh Lime Soda", "Beverages", "", 60, 0),
        ("Cold Coffee", "Beverages", "", 120, 0),
    ],
}

_CAFE = {
    "categories": ["Coffee", "Tea", "Snacks", "Bakery", "Cold Drinks"],
    "brands": [],
    "items": [
        ("Espresso", "Coffee", "", 90, 0),
        ("Cappuccino", "Coffee", "", 140, 0),
        ("Cafe Latte", "Coffee", "", 150, 0),
        ("Green Tea", "Tea", "", 70, 0),
        ("Masala Chai", "Tea", "", 40, 0),
        ("Veg Sandwich", "Snacks", "", 120, 0),
        ("French Fries", "Snacks", "", 110, 0),
        ("Chocolate Muffin", "Bakery", "", 90, 0),
        ("Croissant", "Bakery", "", 100, 0),
        ("Cold Coffee", "Cold Drinks", "", 130, 0),
        ("Iced Tea", "Cold Drinks", "", 100, 0),
    ],
}

_BAR = {
    "categories": ["Cocktails", "Beer", "Spirits", "Starters", "Soft Drinks"],
    "brands": [],
    "items": [
        ("Mojito", "Cocktails", "", 320, 0),
        ("Margarita", "Cocktails", "", 350, 0),
        ("Draught Beer Pint", "Beer", "", 250, 0),
        ("Whisky 30ml", "Spirits", "", 300, 0),
        ("Vodka 30ml", "Spirits", "", 280, 0),
        ("Peanut Masala", "Starters", "", 120, 0),
        ("Chicken Wings", "Starters", "", 260, 0),
        ("Cola", "Soft Drinks", "", 60, 0),
        ("Soda", "Soft Drinks", "", 40, 0),
    ],
}

_RESTAURANT_CATALOGS = {
    "restaurant": _RESTAURANT,
    "cafe": _CAFE,
    "bar": _BAR,
}

RESTAURANT_KEYS = set(_RESTAURANT_CATALOGS.keys())


def is_restaurant_type(business_type):
    return (business_type or "").strip().lower() in RESTAURANT_KEYS


def get_starter_data_any(business_type):
    """Starter catalog for either a retail OR restaurant business type."""
    key = (business_type or "").strip().lower()
    if key in _RESTAURANT_CATALOGS:
        return _RESTAURANT_CATALOGS[key]
    return _CATALOGS.get(key, _CATALOGS["other"])
