import frappe
import json


def _load(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


@frappe.whitelist()
def create_pos_sale(items, payments, customer=None, pos_profile=None,
                    update_stock=1, cashier=None, discount_amount=0,
                    client_ref=None):
    """Create AND submit a POS Sales Invoice in one atomic call.

    On a shared multi-shop site each shop has its OWN company + currency, so we
    pin the invoice to the shop's company currency (via the POS Profile) and do
    NOT inherit the shared/other-currency selling price list — item rates are
    passed explicitly by the caller.

    `client_ref` is an app-generated idempotency key. Offline sales are queued
    and retried on reconnect; if the FIRST attempt actually committed but its
    response was lost, the retry carries the same client_ref and we return the
    already-created invoice instead of billing the customer twice. The key is
    stored in the invoice's `po_no` field (unused by this POS).
    """
    items = _load(items)
    payments = _load(payments)

    # The app may send a STALE pos_profile cached from a different shop (each
    # shop is its own site with exactly one POS Profile). If the given profile
    # doesn't exist on THIS site, fall back to this site's real POS Profile.
    if not pos_profile or not frappe.db.exists("POS Profile", pos_profile):
        pos_profile = frappe.db.get_value(
            "POS Profile", {"disabled": 0}, "name")             or frappe.db.get_value("POS Profile", {}, "name")

    # Idempotency: a sale with this client_ref already posted -> return it.
    if client_ref:
        existing = frappe.db.get_value(
            "Sales Invoice", {"po_no": client_ref, "docstatus": 1}, "name")
        if existing:
            si = frappe.get_doc("Sales Invoice", existing)
            return {
                "name": si.name,
                "grand_total": si.grand_total,
                "net_total": si.net_total,
                "total_taxes_and_charges": si.total_taxes_and_charges,
                "status": si.status,
                "duplicate": 1,
            }

    company = frappe.db.get_value("POS Profile", pos_profile, "company") \
        if pos_profile else None
    currency = frappe.db.get_value("Company", company, "default_currency") \
        if company else None
    s_warehouse = frappe.db.get_value(
        "POS Profile", pos_profile, "warehouse") if pos_profile else None

    from aidots_hospitality.tenant.licence import enforce_shop_active
    enforce_shop_active(company)

    # GST (inclusive, per item): each line carries its own Item Tax Template so
    # ERPNext splits the tax OUT of the GST-inclusive rate (retail MRP). We add
    # one inclusive Output GST tax row below when any line is taxable. The rate
    # comes from the item's custom_gst_rate; the caller may also override it by
    # sending `gst_rate` on the line. Shared with credit sales + returns.
    from aidots_hospitality.retail_operations.api.gst import (
        apply_gst_to_lines, inclusive_gst_tax_row)

    inv_items = []
    for i in items:
        line = {
            "item_code": i.get("item_code") or i.get("item"),
            "qty": i.get("qty", 1),
            "rate": i.get("rate", 0),
        }
        if i.get("gst_rate") is not None:
            line["gst_rate"] = i.get("gst_rate")
        sn = i.get("serial_no") or i.get("serial_nos")
        if isinstance(sn, list):
            sn = chr(10).join([str(x).strip() for x in sn if str(x).strip()])
        if sn and frappe.db.get_value("Item", line["item_code"], "has_serial_no"):
            line["use_serial_batch_fields"] = 1
            line["serial_no"] = sn
        bn = i.get('batch_no')
        if not bn and frappe.db.get_value('Item', line['item_code'], 'has_batch_no'):
            bn = _fefo_batch(line['item_code'], s_warehouse, float(line.get('qty') or 1))
        if bn:
            line['use_serial_batch_fields'] = 1
            line['batch_no'] = bn
        inv_items.append(line)
    any_gst = apply_gst_to_lines(company, inv_items)

    inv_payments = []
    for p in payments:
        inv_payments.append({
            "mode_of_payment": p.get("mode_of_payment", "Cash"),
            "amount": p.get("amount", 0),
        })

    doc = {
        "doctype": "Sales Invoice",
        "customer": customer or "Walk-In Customer",
        "pos_profile": pos_profile,
        "is_pos": 1,
        "update_stock": int(update_stock or 0),
        "ignore_pricing_rule": 1,
        "items": inv_items,
        "payments": inv_payments,
    }
    if company:
        doc["company"] = company
    if cashier:
        doc["remarks"] = "Cashier: {}".format(cashier)
    if client_ref:
        doc["po_no"] = client_ref  # idempotency token (see docstring)
    # Inclusive GST: one Output GST tax row, rate 0 so ONLY items that carry an
    # Item Tax Template are taxed (at their per-item rate). included_in_print_rate
    # makes ERPNext back-calculate net_amount out of the inclusive item rate, so
    # grand_total stays exactly what the app charged.
    if any_gst and company:
        row = inclusive_gst_tax_row(company)
        if row:
            doc["taxes"] = [row]
    # Bill-level discount (absolute rupees, computed by the app). Applied on the
    # Net Total so tax is charged on the discounted value (GST-correct), and the
    # invoice grand_total matches the amount the app charged (no mismatch).
    disc = float(discount_amount or 0)
    if disc > 0:
        doc["apply_discount_on"] = "Net Total"
        doc["discount_amount"] = disc
    if currency:
        # Pin currency + rates to the shop's company so a shared GBP price
        # list / customer can't force a currency mismatch with the shop's
        # INR accounts.
        doc["currency"] = currency
        doc["conversion_rate"] = 1
        doc["selling_price_list"] = None
        doc["price_list_currency"] = currency
        doc["plc_conversion_rate"] = 1

    si = frappe.get_doc(doc)
    si.insert(ignore_permissions=True)
    si.submit()
    frappe.db.commit()

    return {
        "name": si.name,
        "grand_total": si.grand_total,
        "net_total": si.net_total,
        "total_taxes_and_charges": si.total_taxes_and_charges,
        "status": si.status,
    }


@frappe.whitelist()
def get_item_sales_rank(days=None):
	"""Return {item_code: total_qty_sold} across submitted Sales Invoices.

	Used by the POS Sale screen to show best-selling items first. Optionally
	restrict to the last `days` days. Read-only; safe for all POS users.
	"""
	values = {}
	cond = ""
	if days:
		cond = "AND si.posting_date >= DATE_SUB(CURDATE(), INTERVAL %(days)s DAY)"
		values["days"] = int(days)

	rows = frappe.db.sql(
		"""
		SELECT sii.item_code AS item_code, SUM(sii.qty) AS qty
		FROM `tabSales Invoice Item` sii
		INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
		WHERE si.docstatus = 1 {cond}
		GROUP BY sii.item_code
		""".format(cond=cond),
		values,
		as_dict=True,
	)
	return {r["item_code"]: float(r["qty"] or 0) for r in rows if r.get("item_code")}


@frappe.whitelist()
def create_pos_return(items, pos_profile=None, return_against=None, customer=None, update_stock=1):
	"""Create + submit a return (credit note) for a retail POS return.

	items: JSON list of {item_code, qty, rate}. qty is the (positive) return
	quantity; it is stored as negative on the credit note. update_stock=1 puts
	the returned goods back into inventory.
	"""
	import json
	from frappe.utils import flt

	if isinstance(items, str):
		items = json.loads(items)

	# --- Over-return guard -------------------------------------------------
	# Prevent refunding / restocking MORE than was actually sold. We only
	# enforce when the return is linked to a real Sales Invoice; manual returns
	# (no valid return_against) are left exactly as before, so no other shop's
	# flow changes. `si_source` is also what we link the credit note to, so a
	# non-Sales-Invoice id (e.g. a POS Invoice) never triggers a wrong-doctype
	# validation error — it simply stays unlinked (as it did previously).
	si_source = return_against if (return_against and
		frappe.db.exists("Sales Invoice", return_against)) else None
	if si_source:
		sold = {}
		for r in frappe.db.sql(
			"""SELECT item_code, SUM(qty) AS q FROM `tabSales Invoice Item`
			   WHERE parent=%s GROUP BY item_code""", si_source, as_dict=True):
			sold[r.item_code] = flt(r.q)
		# Credit notes store returned qty as negative; ABS + SUM = total returned.
		returned = {}
		for r in frappe.db.sql(
			"""SELECT sii.item_code AS item_code, SUM(ABS(sii.qty)) AS q
			   FROM `tabSales Invoice Item` sii
			   JOIN `tabSales Invoice` si ON si.name = sii.parent
			   WHERE si.docstatus=1 AND si.is_return=1 AND si.return_against=%s
			   GROUP BY sii.item_code""", si_source, as_dict=True):
			returned[r.item_code] = flt(r.q)
		for it in items:
			ic = it.get("item_code")
			want = abs(flt(it.get("qty") or 0))
			allowed = flt(sold.get(ic, 0)) - flt(returned.get(ic, 0))
			if want > allowed + 0.0001:
				frappe.throw(
					"Cannot return {0} x {1}: only {2} left to return on bill {3} "
					"(sold {4}, already returned {5}).".format(
						want, ic, allowed, si_source,
						flt(sold.get(ic, 0)), flt(returned.get(ic, 0))))

	# A regular (is_pos=0) credit note does NOT auto-fill the item warehouse from
	# the POS Profile the way a POS invoice does, so with update_stock=1 ERPNext
	# demands a warehouse. Resolve it robustly: POS Profile -> the company's
	# store warehouse. The app does not always send pos_profile, so we fall back
	# to the shop's own company + a real (non-transit) warehouse.
	company = frappe.db.get_value("POS Profile", pos_profile, "company") \
		if pos_profile else None
	if not company:
		company = frappe.defaults.get_user_default("Company") \
			or frappe.db.get_value("Company", {}, "name")
	warehouse = frappe.db.get_value("POS Profile", pos_profile, "warehouse") \
		if pos_profile else None
	if not warehouse:
		# The app may not send pos_profile; use the shop's POS Profile warehouse
		# (where sales + stock actually live) so the return restocks the RIGHT
		# bin — not some other company warehouse.
		warehouse = frappe.db.get_value(
			"POS Profile", {"company": company} if company else {}, "warehouse")
	if not warehouse and company:
		warehouse = frappe.db.get_value(
			"Warehouse",
			{"company": company, "is_group": 0,
			 "warehouse_type": ["!=", "Transit"]},
			"name") or frappe.db.get_value(
			"Warehouse", {"company": company, "is_group": 0}, "name")

	inv_items = []
	for it in items:
		line = {
			"item_code": it.get("item_code"),
			"qty": -abs(flt(it.get("qty") or 0)),
			"rate": flt(it.get("rate") or 0),
			# A Manual return has no original invoice (return_against) to source
			# the cost from, and seeded items may have zero valuation, which would
			# otherwise block the restock with "Valuation Rate required". Allow the
			# item back in at zero valuation when no cost is on record.
			"allow_zero_valuation_rate": 1,
		}
		if it.get("gst_rate") is not None:
			line["gst_rate"] = it.get("gst_rate")
		if warehouse:
			line["warehouse"] = warehouse
		inv_items.append(line)

	# Inclusive per-item GST on the credit note too, so a return reverses the
	# GST proportionally (same treatment as the original sale).
	from aidots_hospitality.retail_operations.api.gst import (
		apply_gst_to_lines, inclusive_gst_tax_row)
	any_gst = apply_gst_to_lines(company, inv_items)

	currency = frappe.db.get_value("Company", company, "default_currency") if company else None

	doc = {
		"doctype": "Sales Invoice",
		"customer": customer or "Walk-In Customer",
		"pos_profile": pos_profile,
		"is_pos": 0,            # plain credit note — avoids POS negative-payment validation
		"is_return": 1,
		"return_against": si_source,
		"update_stock": int(update_stock or 0),
		"ignore_pricing_rule": 1,
		"items": inv_items,
	}
	if any_gst and company:
		row = inclusive_gst_tax_row(company)
		if row:
			doc["taxes"] = [row]
	if warehouse:
		doc["set_warehouse"] = warehouse
	if company:
		doc["company"] = company
	if currency:
		doc["currency"] = currency
		doc["conversion_rate"] = 1
		doc["selling_price_list"] = None
		doc["price_list_currency"] = currency
		doc["plc_conversion_rate"] = 1

	si = frappe.get_doc(doc)
	# Restaurant/made-to-order items skip stock-availability checks; harmless for retail.
	si.validate_stock_availablility = lambda: None
	si.insert(ignore_permissions=True)
	si.submit()
	frappe.db.commit()

	return {
		"name": si.name,
		"grand_total": si.grand_total,
		"rounded_total": si.rounded_total,
		"refund_amount": abs(flt(si.rounded_total or si.grand_total)),
	}


def _fefo_batch(item_code, warehouse, qty):
    """First-Expiry-First-Out: the earliest-expiry batch of item_code with
    enough stock in `warehouse` (else the earliest batch with any stock)."""
    if not warehouse:
        return None
    try:
        from erpnext.stock.doctype.batch.batch import get_batch_qty
    except Exception:
        return None
    batches = frappe.get_all(
        "Batch", filters={"item": item_code, "disabled": 0},
        fields=["name", "expiry_date"])
    batches.sort(key=lambda b: (b.get('expiry_date') is None, str(b.get('expiry_date') or '')))
    fallback = None
    for b in batches:
        try:
            avail = get_batch_qty(b['name'], warehouse) or 0
        except Exception:
            avail = 0
        if avail >= qty:
            return b['name']
        if avail > 0 and fallback is None:
            fallback = b['name']
    return fallback
