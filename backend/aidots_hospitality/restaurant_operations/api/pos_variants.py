"""POS item variations for EasyPOS.

Each variation is a REAL, separately-sellable child Item with its own price
(Item Price) and stock (Bin), linked to its parent via the custom field
`custom_parent_item`. The app:
  - save_item_variants(parent_item, variants) -> create/update the children
  - get_item_variants(item_code)              -> list a parent's children
  - get_variant_map()                         -> {parent: [children]} for the POS
Child items are hidden from the flat catalog by the app (it filters out any
item_code that appears in the variant map).
"""

import json
import frappe
from frappe.utils import flt

_PARENT_FIELD = "custom_parent_item"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _has_parent_field():
    return bool(frappe.db.exists(
        "Custom Field", {"dt": "Item", "fieldname": _PARENT_FIELD}))


def _ensure_parent_field():
    """Create the Item.custom_parent_item link field once (idempotent)."""
    if _has_parent_field():
        return
    try:
        frappe.get_doc({
            "doctype": "Custom Field",
            "dt": "Item",
            "fieldname": _PARENT_FIELD,
            "label": "Parent Item (POS Variant)",
            "fieldtype": "Data",
            "hidden": 1,
            "insert_after": "item_group",
        }).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


def _shop_context():
    """(company, warehouse) for THIS shop's site."""
    try:
        from aidots_hospitality.tenant import api as tapi
        ctx = tapi.get_shop_context()
        d = ctx.get("data", ctx) if isinstance(ctx, dict) else ctx
        if d and d.get("company") and d.get("warehouse"):
            return d.get("company"), d.get("warehouse")
    except Exception:
        pass
    prof = frappe.db.get_value("POS Profile", {}, "name")
    company = frappe.db.get_value("POS Profile", prof, "company") \
        if prof else frappe.db.get_value("Company", {}, "name")
    wh = (frappe.db.get_value("POS Profile", prof, "warehouse") if prof else None) \
        or frappe.db.get_value(
            "Warehouse", {"company": company, "is_group": 0}, "name")
    return company, wh


def _price_list():
    return frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name") \
        or "Standard Selling"


def _set_price(item_code, rate):
    pl = _price_list()
    existing = frappe.db.get_value(
        "Item Price", {"item_code": item_code, "price_list": pl, "selling": 1},
        "name")
    if existing:
        frappe.db.set_value("Item Price", existing, "price_list_rate", flt(rate))
    else:
        frappe.get_doc({
            "doctype": "Item Price", "item_code": item_code,
            "price_list": pl, "selling": 1, "price_list_rate": flt(rate),
        }).insert(ignore_permissions=True)


def _set_absolute_stock(item_code, warehouse, qty, company, valuation):
    """Reconcile the child item's stock to the absolute `qty`. Handles the
    brand-new-shop 'Opening Entry' rule the same way the app's Stock
    Adjustment does."""
    qty = flt(qty)
    cur = frappe.db.get_value(
        "Bin", {"item_code": item_code, "warehouse": warehouse},
        "actual_qty") or 0
    if abs(flt(cur) - qty) < 0.001:
        return
    base = {
        "doctype": "Stock Reconciliation",
        "purpose": "Stock Reconciliation",
        "posting_date": frappe.utils.nowdate(),
        "company": company,
        "items": [{
            "item_code": item_code, "warehouse": warehouse, "qty": qty,
            "valuation_rate": flt(valuation) if flt(valuation) > 0 else 1,
        }],
    }
    try:
        doc = frappe.get_doc(dict(base))
        doc.insert(ignore_permissions=True)
        doc.submit()
    except Exception as e:
        msg = str(e)
        if ("Opening Entry" in msg or "Asset/Liability" in msg
                or "OpeningEntryAccountError" in msg):
            frappe.db.rollback()
            abbr = frappe.db.get_value("Company", company, "abbr") or ""
            d2 = dict(base)
            d2["purpose"] = "Opening Stock"
            d2["expense_account"] = "Temporary Opening - %s" % abbr
            doc = frappe.get_doc(d2)
            doc.insert(ignore_permissions=True)
            doc.submit()
        else:
            raise


def _unique_code(parent_item, name):
    base = ("%s - %s" % (parent_item, name)).strip()
    code = base
    i = 2
    while frappe.db.exists("Item", code):
        code = "%s %d" % (base, i)
        i += 1
    return code


# --------------------------------------------------------------------------- #
# whitelisted API
# --------------------------------------------------------------------------- #
@frappe.whitelist()
def save_item_variants(parent_item, variants):
    """Create/update the child variant items for a parent. Variants missing
    from the new list are disabled (never hard-deleted, to protect history)."""
    if isinstance(variants, str):
        variants = json.loads(variants or "[]")
    _ensure_parent_field()
    company, warehouse = _shop_context()

    if not frappe.db.exists("Item", parent_item):
        frappe.throw("Parent item not found: %s" % parent_item)
    parent = frappe.get_doc("Item", parent_item)
    group = parent.item_group
    uom = parent.stock_uom or "Nos"

    kept = set()
    for v in variants:
        name = (v.get("name") or "").strip()
        if not name:
            continue
        rate = flt(v.get("rate"))
        stock = flt(v.get("stock"))
        code = v.get("item_code")

        if code and frappe.db.exists("Item", code):
            it = frappe.get_doc("Item", code)
            it.item_name = name
            it.disabled = 0
            it.brand = parent.brand
            it.set(_PARENT_FIELD, parent_item)
            it.save(ignore_permissions=True)
        else:
            new_code = _unique_code(parent_item, name)
            it = frappe.get_doc({
                "doctype": "Item",
                "item_code": new_code,
                "item_name": name,
                "item_group": group,
                "brand": parent.brand,
                "stock_uom": uom,
                "is_stock_item": 1,
                "include_item_in_manufacturing": 0,
                _PARENT_FIELD: parent_item,
            })
            it.insert(ignore_permissions=True)
            code = it.name  # real docname after naming

        code = it.name
        kept.add(code)
        _set_price(code, rate)
        try:
            _set_absolute_stock(code, warehouse, stock, company, rate)
        except Exception:
            frappe.log_error(frappe.get_traceback(),
                             "variant stock set failed: %s" % code)

    # Disable any previously-saved child that the user removed this time.
    for existing in frappe.get_all(
            "Item", filters={_PARENT_FIELD: parent_item, "disabled": 0},
            pluck="name"):
        if existing not in kept:
            frappe.db.set_value("Item", existing, "disabled", 1)

    frappe.db.commit()
    return {"ok": True, "count": len(kept), "parent": parent_item}


@frappe.whitelist()
def get_item_variants(item_code):
    """List a parent's active variants: [{item_code, item_name, rate, stock}]."""
    if not _has_parent_field():
        return []
    company, warehouse = _shop_context()
    rows = frappe.get_all(
        "Item", filters={_PARENT_FIELD: item_code, "disabled": 0},
        fields=["name", "item_name"], order_by="item_name asc")
    pl = _price_list()
    out = []
    for r in rows:
        rate = frappe.db.get_value(
            "Item Price",
            {"item_code": r.name, "price_list": pl, "selling": 1},
            "price_list_rate") or 0
        stock = frappe.db.get_value(
            "Bin", {"item_code": r.name, "warehouse": warehouse},
            "actual_qty") or 0
        out.append({
            "item_code": r.name, "item_name": r.item_name,
            "rate": flt(rate), "stock": flt(stock),
        })
    return out


@frappe.whitelist()
def get_variant_map():
    """{parent_item_code: [{item_code, item_name, rate, stock}, ...]} for the POS."""
    if not _has_parent_field():
        return {}
    company, warehouse = _shop_context()
    rows = frappe.get_all(
        "Item",
        filters={_PARENT_FIELD: ["is", "set"], "disabled": 0},
        fields=["name", "item_name", _PARENT_FIELD])
    pl = _price_list()
    result = {}
    for r in rows:
        parent = r.get(_PARENT_FIELD)
        if not parent:
            continue
        rate = frappe.db.get_value(
            "Item Price",
            {"item_code": r.name, "price_list": pl, "selling": 1},
            "price_list_rate") or 0
        stock = frappe.db.get_value(
            "Bin", {"item_code": r.name, "warehouse": warehouse},
            "actual_qty") or 0
        result.setdefault(parent, []).append({
            "item_code": r.name, "item_name": r.item_name,
            "rate": flt(rate), "stock": flt(stock),
        })
    return result
