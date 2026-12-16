import frappe
from frappe.utils import flt


@frappe.whitelist()
def get_stock_levels(warehouse, item_group=None, search=None, limit=50, offset=0):
    """Get stock levels for all items in a warehouse."""
    conditions = ["b.warehouse = %s", "i.disabled = 0", "i.is_stock_item = 1"]
    params = [warehouse]

    if item_group:
        conditions.append("i.item_group = %s")
        params.append(item_group)

    if search:
        conditions.append("(i.name LIKE %s OR i.item_name LIKE %s)")
        params.extend([f"%{search}%", f"%{search}%"])

    params.extend([int(limit), int(offset)])

    items = frappe.db.sql(
        """
        SELECT
            i.name as item_code,
            i.item_name,
            i.item_group,
            i.stock_uom as uom,
            i.image,
            b.actual_qty,
            b.reserved_qty,
            b.ordered_qty,
            b.projected_qty,
            b.warehouse
        FROM `tabBin` b
        JOIN `tabItem` i ON i.name = b.item_code
        WHERE {conditions}
        ORDER BY i.item_name
        LIMIT %s OFFSET %s
        """.format(conditions=" AND ".join(conditions)),
        params,
        as_dict=True,
    )

    for item in items:
        reorder = frappe.db.get_value(
            "Item Reorder",
            {"parent": item.item_code, "warehouse": warehouse},
            ["warehouse_reorder_level", "warehouse_reorder_qty"],
            as_dict=True,
        ) or {}
        item.reorder_level = reorder.get("warehouse_reorder_level") or 0
        item.reorder_qty = reorder.get("warehouse_reorder_qty") or 0
        item.available_qty = flt(item.actual_qty) - flt(item.reserved_qty)
        item.is_low_stock = (
            item.reorder_level and flt(item.actual_qty) <= flt(item.reorder_level)
        )
        item.is_out_of_stock = flt(item.actual_qty) <= 0

    return items


@frappe.whitelist()
def get_item_stock(item_code, warehouse):
    """Get stock details for a single item in a warehouse."""
    from erpnext.stock.utils import get_stock_balance

    qty = get_stock_balance(item_code, warehouse)

    bin_data = frappe.db.get_value(
        "Bin",
        {"item_code": item_code, "warehouse": warehouse},
        ["actual_qty", "reserved_qty", "ordered_qty", "projected_qty"],
        as_dict=True,
    ) or {}

    item = frappe.db.get_value(
        "Item",
        item_code,
        ["item_name", "stock_uom", "image"],
        as_dict=True,
    )

    # Reorder level lives in the `Item Reorder` child table (per warehouse) —
    # it is NOT a column on the Item doctype. Read it via db.get_value (which
    # bypasses per-user permission), matching get_stock_levels above.
    reorder = frappe.db.get_value(
        "Item Reorder",
        {"parent": item_code, "warehouse": warehouse},
        ["warehouse_reorder_level", "warehouse_reorder_qty"],
        as_dict=True,
    ) or {}

    return {
        "item_code": item_code,
        "item_name": item.item_name if item else "",
        "uom": item.stock_uom if item else "",
        "image": item.image if item else "",
        "warehouse": warehouse,
        "actual_qty": flt(bin_data.get("actual_qty")),
        "reserved_qty": flt(bin_data.get("reserved_qty")),
        "ordered_qty": flt(bin_data.get("ordered_qty")),
        "projected_qty": flt(bin_data.get("projected_qty")),
        "available_qty": qty,
        "reorder_level": flt(reorder.get("warehouse_reorder_level")),
        "reorder_qty": flt(reorder.get("warehouse_reorder_qty")),
    }


@frappe.whitelist()
def get_low_stock_items(warehouse):
    """Get items below reorder level in a warehouse.

    Reorder levels live in the `Item Reorder` child table (per warehouse), NOT
    as a column on Item — so we JOIN that table instead of the (non-existent)
    `i.reorder_level` column.
    """
    items = frappe.db.sql(
        """
        SELECT
            i.name as item_code,
            i.item_name,
            i.item_group,
            i.stock_uom as uom,
            b.actual_qty,
            b.warehouse,
            ir.warehouse_reorder_level AS reorder_level
        FROM `tabBin` b
        JOIN `tabItem` i ON i.name = b.item_code
        JOIN `tabItem Reorder` ir
             ON ir.parent = i.name AND ir.warehouse = b.warehouse
        WHERE b.warehouse = %s
          AND i.disabled = 0
          AND i.is_stock_item = 1
          AND ir.warehouse_reorder_level > 0
          AND b.actual_qty <= ir.warehouse_reorder_level
        ORDER BY b.actual_qty ASC
        """,
        warehouse,
        as_dict=True,
    )

    for item in items:
        item.is_out_of_stock = flt(item.actual_qty) <= 0
        item.deficit = flt(item.reorder_level) - flt(item.actual_qty)

    return items


@frappe.whitelist()
def update_stock(item_code, warehouse, qty, purpose="Material Receipt", company=None):
    """Create a Stock Entry to adjust stock (receipt or issue)."""
    if not company:
        company = frappe.defaults.get_user_default("Company")

    if not company:
        frappe.throw("Please set a default company")

    qty = flt(qty)
    if qty == 0:
        frappe.throw("Quantity cannot be zero")

    stock_entry_type = purpose
    if qty < 0:
        stock_entry_type = "Material Issue"
        qty = abs(qty)

    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = stock_entry_type
    se.company = company

    se.append(
        "items",
        {
            "item_code": item_code,
            "qty": qty,
            "t_warehouse": warehouse if stock_entry_type == "Material Receipt" else None,
            "s_warehouse": warehouse if stock_entry_type == "Material Issue" else None,
        },
    )

    se.insert()
    se.submit()
    frappe.db.commit()

    return {
        "stock_entry": se.name,
        "item_code": item_code,
        "qty": qty,
        "type": stock_entry_type,
        "warehouse": warehouse,
    }


@frappe.whitelist()
def get_warehouses(company=None):
    """List warehouses for the company."""
    if not company:
        company = frappe.defaults.get_user_default("Company")

    filters = {"is_group": 0}
    if company:
        filters["company"] = company

    warehouses = frappe.get_all(
        "Warehouse",
        filters=filters,
        fields=["name", "warehouse_name", "warehouse_type", "parent_warehouse"],
        order_by="warehouse_name",
    )

    return warehouses


@frappe.whitelist()
def get_item_stock_status():
	"""Return {item_code: {"qty": float, "reorder": float}} for every item.

	qty     = total actual_qty across all warehouses (from Bin)
	reorder = highest warehouse reorder level for the item (0 if none set)

	Used by the POS Sale screen to colour items In stock / Low / Out of stock.
	Read-only; safe for all POS users.
	"""
	qty_rows = frappe.db.sql(
		"""
		SELECT item_code, SUM(actual_qty) AS qty
		FROM `tabBin`
		GROUP BY item_code
		""",
		as_dict=True,
	)
	reorder_rows = frappe.db.sql(
		"""
		SELECT parent AS item_code, MAX(warehouse_reorder_level) AS lvl
		FROM `tabItem Reorder`
		GROUP BY parent
		""",
		as_dict=True,
	)
	reorder_map = {r["item_code"]: float(r["lvl"] or 0) for r in reorder_rows}
	qty_map = {r["item_code"]: float(r["qty"] or 0)
	           for r in qty_rows if r["item_code"]}

	# Shop-wide low-stock threshold: applies to every item that has no
	# per-item reorder level, so the owner sets ONE number for all items.
	from frappe.utils import flt
	threshold = flt(frappe.db.get_default("pos_low_stock_threshold") or 0)

	# Per-item expiry date (optional custom field). Guarded because the column
	# may not exist on every site — never break the Sale-screen stock badges.
	exp_map = {}
	try:
		exp_rows = frappe.db.sql(
			"""SELECT name, custom_expiry_date FROM `tabItem`
			   WHERE custom_expiry_date IS NOT NULL""", as_dict=True)
		exp_map = {r["name"]: str(r["custom_expiry_date"])
		           for r in exp_rows if r.get("custom_expiry_date")}
	except Exception:
		exp_map = {}

	# Include EVERY stock item (not only those that have a Bin) so a
	# zero-stock item shows "Out of stock" (red) in the POS rather than no
	# badge at all.
	serial_set = set(frappe.get_all(
		"Item", filters={"has_serial_no": 1}, pluck="name"))
	out = {}
	for code in frappe.get_all(
		"Item", filters={"disabled": 0, "is_stock_item": 1}, pluck="name"):
		out[code] = {
			"qty": qty_map.get(code, 0.0),
			"reorder": reorder_map.get(code) or threshold,
			"expiry": exp_map.get(code),
			"serial": code in serial_set,
		}
	return out


@frappe.whitelist()
def get_reorder_levels():
    """Return {item_code: reorder_level} from the `Item Reorder` child table.

    The Inventory/Sale screens use THIS instead of hitting
    `/api/resource/Item Reorder` directly — that REST path enforces per-user
    doctype permissions and 403s for POS/cashier roles that lack read access to
    the Item Reorder doctype. Reading it here via server-side SQL in a
    whitelisted method returns the same data safely (no per-user permission).
    """
    rows = frappe.db.sql(
        """
        SELECT parent AS item_code, MAX(warehouse_reorder_level) AS lvl
        FROM `tabItem Reorder`
        GROUP BY parent
        """,
        as_dict=True,
    )
    return {r["item_code"]: flt(r["lvl"] or 0)
            for r in rows if r.get("item_code")}


@frappe.whitelist()
def set_item_reorder_level(item_code, level, warehouse=None):
	"""Set (or clear) an item's reorder level, so the POS shows Low/Out alerts
	at the owner's threshold instead of a hardcoded number.

	level <= 0 clears the reorder level (no low-stock warning). The app reads
	this value back via get_item_stock_status / the Item Reorder table.
	"""
	from frappe.utils import flt

	level = flt(level)
	if not frappe.db.exists("Item", item_code):
		frappe.throw("Item not found: {0}".format(item_code))

	if not warehouse:
		# Prefer the warehouse where the item actually holds stock ...
		warehouse = frappe.db.get_value("Bin", {"item_code": item_code}, "warehouse")
	if not warehouse:
		# ... else a real (non-transit) store ...
		warehouse = frappe.db.get_value(
			"Warehouse",
			{"is_group": 0, "warehouse_type": ["!=", "Transit"]},
			"name")
	if not warehouse:
		# ... else any leaf warehouse.
		warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")

	item = frappe.get_doc("Item", item_code)
	existing = [r for r in item.reorder_levels
	            if (not warehouse or r.warehouse == warehouse)]

	if level <= 0:
		# Clear: drop reorder rows for this warehouse.
		item.reorder_levels = [r for r in item.reorder_levels
		                       if warehouse and r.warehouse != warehouse]
	elif existing:
		for r in existing:
			r.warehouse_reorder_level = level
			if not r.warehouse_reorder_qty:
				r.warehouse_reorder_qty = level
	else:
		item.append("reorder_levels", {
			"warehouse": warehouse,
			"warehouse_reorder_level": level,
			"warehouse_reorder_qty": level,
			"material_request_type": "Purchase",
		})

	item.save(ignore_permissions=True)
	frappe.db.commit()
	return {"item_code": item_code, "reorder_level": level, "warehouse": warehouse}


@frappe.whitelist()
def get_low_stock_threshold():
	"""Shop-wide low-stock threshold (applies to all items without a per-item
	reorder level). 0 means no low-stock warning."""
	from frappe.utils import flt
	return {"threshold": flt(frappe.db.get_default("pos_low_stock_threshold") or 0)}


@frappe.whitelist()
def set_low_stock_threshold(value):
	"""Set the shop-wide low-stock threshold for all items at once."""
	from frappe.utils import flt
	v = flt(value)
	frappe.db.set_default("pos_low_stock_threshold", v)
	frappe.db.commit()
	return {"threshold": v}


@frappe.whitelist()
def get_item_batches(item_code):
    """Return the in-stock batches of a batch-tracked item, each with its qty
    and expiry, sorted FEFO (earliest expiry first). This is what lets a shop
    see MIXED LOTS of the same item — e.g. an old expired batch alongside a new
    fresh one — instead of a single per-item expiry.

    Reads Batch.batch_qty (maintained by ERPNext across warehouses in v15)."""
    out = []
    for b in frappe.get_all("Batch", filters={"item": item_code},
                            fields=["name", "expiry_date", "batch_qty"]):
        qty = flt(b.get("batch_qty") or 0)
        if qty > 0:
            out.append({
                "batch_no": b["name"],
                "expiry": str(b["expiry_date"]) if b.get("expiry_date") else None,
                "qty": qty,
            })
    # FEFO: earliest expiry first; undated batches last.
    out.sort(key=lambda x: (x["expiry"] is None, x["expiry"] or ""))
    return out


@frappe.whitelist()
def set_item_cost(item_code, cost):
    """Set an item's purchase/cost price (last_purchase_rate) so the Sales
    Report can compute its profit. A quick stand-in for recording a full
    Purchase; a real Purchase later overrides this value automatically."""
    cost = float(cost or 0)
    if not item_code or not frappe.db.exists("Item", item_code):
        frappe.throw("Item not found: {}".format(item_code))
    frappe.db.set_value("Item", item_code, "last_purchase_rate", cost)
    frappe.db.commit()
    return {"item_code": item_code, "last_purchase_rate": cost}


@frappe.whitelist()
def get_item_serials(item_code):
    """Available (in-stock) serial numbers for an item in this shop's
    warehouse, for the sale serial picker."""
    wh = None
    prof = frappe.db.get_value(
        "POS Profile User", {"user": frappe.session.user}, "parent")
    if prof:
        wh = frappe.db.get_value("POS Profile", prof, "warehouse")
    filters = {"item_code": item_code, "status": "Active"}
    if wh:
        filters["warehouse"] = wh
    rows = frappe.get_all(
        "Serial No", filters=filters, fields=["name as serial_no"],
        limit_page_length=0, ignore_permissions=True)
    return {"serials": [r["serial_no"] for r in rows]}


@frappe.whitelist()
def get_item_barcodes():
    """Return {item_code: barcode} from the `Item Barcode` child table.

    The app uses THIS instead of GET /api/resource/Item Barcode. That REST path
    is blocked for child tables entirely — istable doctypes cannot be queried
    directly, even after granting DocPerms (has_permission still returns False).
    Reading via server-side SQL in a whitelisted method returns the data safely,
    so an edited item shows its saved SKU and barcode scans resolve at the till.
    """
    rows = frappe.db.sql(
        "SELECT parent AS item_code, barcode FROM `tabItem Barcode` "
        "WHERE IFNULL(barcode, '') != '' ORDER BY idx",
        as_dict=True,
    )
    out = {}
    for r in rows:
        code = r.get("item_code")
        if code and code not in out:
            out[code] = r.get("barcode")
    return out


@frappe.whitelist()
def set_item_blocked(item_code, blocked):
    """Block / unblock an item from being sold (retail equivalent of the
    restaurant 'Sold Out'/86). Self-heals the custom_sold_out Check on Item so
    any shop's site gets the field on first use."""
    if not item_code or not frappe.db.exists("Item", item_code):
        frappe.throw("Item not found: {}".format(item_code))
    if not frappe.db.has_column("Item", "custom_sold_out"):
        try:
            from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
            create_custom_fields({"Item": [
                {"fieldname": "custom_sold_out", "label": "Sold Out / Blocked",
                 "fieldtype": "Check", "insert_after": "disabled"},
            ]}, ignore_validate=True)
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
    on = 1 if str(blocked).strip().lower() in ("1", "true", "yes") else 0
    if frappe.db.has_column("Item", "custom_sold_out"):
        frappe.db.set_value("Item", item_code, "custom_sold_out", on,
                            update_modified=False)
        frappe.db.commit()
    return {"item_code": item_code, "blocked": on}
