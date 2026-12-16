import frappe
import json
from frappe.utils import flt


def _load(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


def _company_for(pos_profile):
    return frappe.db.get_value("POS Profile", pos_profile, "company") \
        if pos_profile else None


def _ensure_company_defaults(company):
    """Perpetual-inventory purchases need these company default accounts. New
    shops are provisioned without them set, so wire them from the existing CoA
    accounts (created with the chart) the first time a purchase runs."""
    if not company:
        return
    wants = {
        "stock_received_but_not_billed": "Stock Received But Not Billed",
        "expenses_included_in_valuation": "Expenses Included In Valuation",
        "stock_adjustment_account": "Stock Adjustment",
    }
    updates = {}
    for fieldname, acc_type in wants.items():
        if not frappe.db.get_value("Company", company, fieldname):
            acc = frappe.db.get_value(
                "Account",
                {"company": company, "account_type": acc_type, "is_group": 0},
                "name",
            )
            if acc:
                updates[fieldname] = acc
    if updates:
        frappe.db.set_value("Company", company, updates)
        frappe.db.commit()


def _cash_account(company, mode_of_payment="Cash"):
    """Best-effort cash/bank account for an immediate (paid) purchase."""
    acc = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )
    if acc:
        return acc
    return frappe.db.get_value("Company", company, "default_cash_account")


def _ensure_batch(batch_id, item_code, expiry_date=None):
    """Create the Batch (with its expiry date) if it doesn't already exist, so
    purchased stock lands in a batch that carries the expiry — for mixed lots
    (old expired batch + new fresh batch of the same item). The item must be
    batch-tracked (has_batch_no=1)."""
    if frappe.db.exists("Batch", batch_id):
        if expiry_date and not frappe.db.get_value("Batch", batch_id, "expiry_date"):
            frappe.db.set_value("Batch", batch_id, "expiry_date", expiry_date)
        return
    doc = {"doctype": "Batch", "batch_id": batch_id, "item": item_code}
    if expiry_date:
        doc["expiry_date"] = expiry_date
    frappe.get_doc(doc).insert(ignore_permissions=True)


@frappe.whitelist()
def create_purchase(items, supplier, pos_profile=None, paid_amount=0,
                    mode_of_payment="Cash", update_stock=1, is_paid=0):
    """Create + submit a Purchase Invoice (goods received) for a supplier.

    items: JSON list of {item_code, qty, rate} where `rate` is the PURCHASE
    price. update_stock=1 raises stock into the shop's warehouse and captures
    the item's cost. A credit purchase leaves an outstanding payable; if
    is_paid / paid_amount is given we mark it paid via the shop's cash account.
    """
    items = _load(items)
    if not supplier:
        frappe.throw("Select a supplier for the purchase.")
    clean = [i for i in items if (i.get("item_code") or i.get("item"))]
    if not clean:
        frappe.throw("Add at least one item to the purchase.")

    warehouse = frappe.db.get_value("POS Profile", pos_profile, "warehouse") \
        if pos_profile else None
    company = _company_for(pos_profile)
    _ensure_company_defaults(company)
    currency = frappe.db.get_value("Company", company, "default_currency") \
        if company else None

    inv_items = []
    for i in clean:
        item_code = i.get("item_code") or i.get("item")
        it = {
            "item_code": item_code,
            "qty": flt(i.get("qty", 1)) or 1,
            "rate": flt(i.get("rate", 0)),
        }
        if warehouse:
            it["warehouse"] = warehouse
        # Batch + expiry capture (mixed lots). The app sends only an EXPIRY DATE
        # for batch-tracked items — we auto-derive the batch id from item+expiry
        # so the shopkeeper never types a batch number. Same expiry merges into
        # one lot; a different expiry makes a new lot. That's what keeps an old
        # (near-expiry) lot separate from a new (fresh) lot. ERPNext v15 accepts
        # the legacy batch_no field when use_serial_batch_fields=1.
        batch_no = (i.get("batch_no") or "").strip()
        expiry = i.get("expiry_date") or None
        # Batch key rules (auto-derived from expiry, no batch no. typed):
        #   same expiry        -> same batch  (qty merges)
        #   different expiry   -> different batch (kept apart)
        #   expiry vs NO expiry-> different batch (a fixed "-NOEXP" bucket)
        #   no expiry + no exp -> same "-NOEXP" batch (qty merges)
        if not batch_no and frappe.db.get_value("Item", item_code, "has_batch_no"):
            if expiry:
                batch_no = "{0}-{1}".format(item_code, expiry)[:140]
            else:
                batch_no = "{0}-NOEXP".format(item_code)[:140]
        if batch_no:
            _ensure_batch(batch_no, item_code, expiry)
            it["use_serial_batch_fields"] = 1
            it["batch_no"] = batch_no
        # Serial capture: serial-tracked items send serial_nos (one per
        # unit). ERPNext creates the Serial No records on submit; qty must
        # equal the number of serials.
        serials = i.get("serial_nos") or i.get("serial_no")
        if isinstance(serials, str):
            serials = [s.strip() for s in serials.replace(",", chr(10)).split(chr(10)) if s.strip()]
        if serials and frappe.db.get_value("Item", item_code, "has_serial_no"):
            it["use_serial_batch_fields"] = 1
            it["serial_no"] = chr(10).join(serials)
            it["qty"] = len(serials)
        inv_items.append(it)

    doc = {
        "doctype": "Purchase Invoice",
        "supplier": supplier,
        "update_stock": int(update_stock or 0),
        "ignore_pricing_rule": 1,
        "items": inv_items,
    }
    if warehouse:
        doc["set_warehouse"] = warehouse
    if company:
        doc["company"] = company
    if currency:
        doc["currency"] = currency
        doc["conversion_rate"] = 1
        doc["buying_price_list"] = None
        doc["price_list_currency"] = currency
        doc["plc_conversion_rate"] = 1

    paid = flt(paid_amount)
    want_paid = int(is_paid or 0) or paid > 0
    acc = _cash_account(company, mode_of_payment) if want_paid else None
    if want_paid and acc:
        doc["is_paid"] = 1
        doc["mode_of_payment"] = mode_of_payment
        doc["cash_bank_account"] = acc
        if paid > 0:
            doc["paid_amount"] = paid

    pi = frappe.get_doc(doc)
    pi.insert(ignore_permissions=True)
    pi.submit()
    frappe.db.commit()
    pi.reload()

    return {
        "name": pi.name,
        "grand_total": pi.grand_total,
        "outstanding_amount": pi.outstanding_amount,
        "paid_amount": pi.paid_amount,
        "status": pi.status,
    }


@frappe.whitelist()
def list_purchases(limit=50):
    """Recent purchases (Purchase Invoices) for THIS shop's company, newest
    first, each with its line items + cost rate. Powers the Purchase history
    tab so the owner can see what was bought and at what cost."""
    company = frappe.db.get_value("Global Defaults", "Global Defaults",
                                  "default_company") or frappe.db.get_value(
        "Company", {}, "name")
    filters = {"docstatus": ["<", 2]}
    if company:
        filters["company"] = company
    invs = frappe.get_all(
        "Purchase Invoice", filters=filters,
        fields=["name", "supplier", "supplier_name", "posting_date",
                "grand_total", "outstanding_amount", "status", "creation"],
        order_by="creation desc", limit=int(limit or 50))
    out = []
    for inv in invs:
        items = frappe.get_all(
            "Purchase Invoice Item", filters={"parent": inv["name"]},
            fields=["item_code", "item_name", "qty", "rate", "amount"],
            order_by="idx")
        out.append({
            "name": inv["name"],
            "supplier": inv.get("supplier_name") or inv.get("supplier") or "",
            "date": str(inv.get("posting_date") or ""),
            "grand_total": inv.get("grand_total") or 0,
            "outstanding": inv.get("outstanding_amount") or 0,
            "status": inv.get("status") or "",
            "items": [{
                "item_code": it.get("item_code"),
                "item_name": it.get("item_name") or it.get("item_code"),
                "qty": it.get("qty") or 0,
                "rate": it.get("rate") or 0,
                "amount": it.get("amount") or 0,
            } for it in items],
        })
    return {"purchases": out}
