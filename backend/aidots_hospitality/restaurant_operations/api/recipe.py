import json

import frappe
from frappe.utils import flt


def _ensure_field():
    """Make sure Item has the hidden custom_recipe (Long Text JSON) field."""
    if not frappe.db.has_column("Item", "custom_recipe"):
        from frappe.custom.doctype.custom_field.custom_field import (
            create_custom_field,
        )

        create_custom_field(
            "Item",
            {
                "fieldname": "custom_recipe",
                "label": "Recipe (JSON)",
                "fieldtype": "Long Text",
                "hidden": 1,
                "no_copy": 1,
            },
        )
        frappe.db.commit()


@frappe.whitelist()
def get_recipe(item_code):
    """Return a dish's recipe: a list of {item, item_name, qty, uom}."""
    if not frappe.db.has_column("Item", "custom_recipe"):
        return []
    raw = frappe.db.get_value("Item", item_code, "custom_recipe")
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception:
        return []


@frappe.whitelist()
def set_recipe(item_code, recipe):
    """Save a dish's recipe (list of {item, item_name, qty, uom})."""
    _ensure_field()
    if isinstance(recipe, str):
        try:
            recipe = json.loads(recipe)
        except Exception:
            recipe = []
    if not isinstance(recipe, list):
        recipe = []
    frappe.db.set_value(
        "Item", item_code, "custom_recipe", json.dumps(recipe),
        update_modified=False,
    )
    frappe.db.commit()
    return {"status": "success", "count": len(recipe)}


# Base units: millilitre for volume, gram for weight. Convert a recipe quantity
# (entered in recipe_uom, e.g. "ml") into the material's STOCK unit (e.g. "L")
# so a dish using "180 ml" correctly deducts 0.18 L of milk.
_FACTORS = {"ml": 1.0, "l": 1000.0, "litre": 1000.0, "g": 1.0, "gram": 1.0,
            "kg": 1000.0, "kilogram": 1000.0,
            "ton": 1000000.0, "tonne": 1000000.0}


def _convert_qty(qty, recipe_uom, stock_uom):
    r = (recipe_uom or "").strip().lower()
    s = (stock_uom or "").strip().lower()
    if r in _FACTORS and s in _FACTORS:
        # Same measurement family (both volume or both weight).
        r_vol = r in ("ml", "l", "litre")
        s_vol = s in ("ml", "l", "litre")
        if r_vol == s_vol:
            return flt(qty) * _FACTORS[r] / _FACTORS[s]
    return flt(qty)


def _issue_warehouse(item_code, company):
    """Warehouse to consume a raw material from: wherever it currently has
    stock, else any Stores warehouse of the company, else any warehouse."""
    wh = frappe.db.get_value(
        "Bin", {"item_code": item_code, "actual_qty": [">", 0]}, "warehouse"
    )
    if wh:
        return wh
    wh = frappe.db.get_value(
        "Warehouse",
        {"company": company, "is_group": 0, "disabled": 0,
         "name": ["like", "Stores%"]},
        "name",
    )
    if wh:
        return wh
    return frappe.db.get_value(
        "Warehouse", {"company": company, "is_group": 0, "disabled": 0}, "name"
    )


def deduct_recipe_stock(doc, method=None):
    """on_submit for POS/Sales Invoice: consume each sold dish's recipe raw
    materials from stock via a Material Issue. Best-effort — it is wrapped so a
    problem (missing ingredient, stock, account) NEVER blocks the actual sale.
    An invoice is only deducted once (guarded by custom_recipe_deducted on the
    Stock Entry remark)."""
    try:
        if not frappe.db.has_column("Item", "custom_recipe"):
            return
        consume = {}
        for row in doc.get("items", []):
            raw = frappe.db.get_value("Item", row.item_code, "custom_recipe")
            if not raw:
                continue
            try:
                recipe = json.loads(raw)
            except Exception:
                continue
            for ing in recipe or []:
                code = ing.get("item")
                q = flt(ing.get("qty"))
                if not (code and q):
                    continue
                # Convert the recipe quantity (e.g. 180 ml) to the material's
                # stock unit (e.g. 0.18 L) before deducting.
                stock_uom = frappe.db.get_value("Item", code, "stock_uom")
                q_stock = _convert_qty(q, ing.get("uom"), stock_uom)
                consume[code] = consume.get(code, 0) + q_stock * flt(row.qty)
        if not consume:
            return

        # Don't double-issue if this invoice was already processed.
        tag = "recipe-issue:{0}".format(doc.name)
        if frappe.db.exists("Stock Entry", {"remarks": tag, "docstatus": 1}):
            return

        se = frappe.new_doc("Stock Entry")
        se.stock_entry_type = "Material Issue"
        se.company = doc.company
        se.remarks = tag
        added = 0
        for code, qty in consume.items():
            if qty <= 0:
                continue
            wh = _issue_warehouse(code, doc.company)
            if not wh:
                continue
            se.append("items", {"item_code": code, "qty": qty, "s_warehouse": wh})
            added += 1
        if not added:
            return
        se.flags.ignore_permissions = True
        se.insert(ignore_permissions=True)
        se.submit()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Recipe stock deduct failed")


def _recipe_company(kot_doc):
    """Best company for a KOT's stock move: the linked invoice's company, else
    the KOT branch's company, else the default company."""
    inv = kot_doc.get("invoice")
    if inv:
        for dt in ("POS Invoice", "Sales Invoice"):
            try:
                c = frappe.db.get_value(dt, inv, "company")
                if c:
                    return c
            except Exception:
                pass
    branch = kot_doc.get("branch")
    if branch:
        c = frappe.db.get_value("Branch", branch, "company") \
            if frappe.db.has_column("Branch", "company") else None
        if c:
            return c
    return frappe.defaults.get_global_default("company")


def _consume_for_items(rows, qty_field):
    """Sum the raw-material quantities (in each material's STOCK unit) needed for
    a list of KOT-item-like rows. qty_field names the dish-quantity field."""
    consume = {}
    for row in rows:
        code = row.get("item") or row.get("item_code")
        dish_qty = flt(row.get(qty_field))
        if not (code and dish_qty):
            continue
        raw = frappe.db.get_value("Item", code, "custom_recipe")
        if not raw:
            continue
        try:
            recipe = json.loads(raw)
        except Exception:
            continue
        for ing in recipe or []:
            ic = ing.get("item")
            q = flt(ing.get("qty"))
            if not (ic and q):
                continue
            stock_uom = frappe.db.get_value("Item", ic, "stock_uom")
            q_stock = _convert_qty(q, ing.get("uom"), stock_uom)
            consume[ic] = consume.get(ic, 0) + q_stock * dish_qty
    return consume


def _apply_consume(consume, company, tag, receipt=False):
    """Create ONE Material Issue (receipt=False) or Material Receipt
    (receipt=True) for the summed consumption. Idempotent by `tag` (stored on
    the Stock Entry remarks). Best-effort: never raises."""
    if not consume or not company:
        return
    if frappe.db.exists("Stock Entry", {"remarks": tag, "docstatus": 1}):
        return
    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = "Material Receipt" if receipt else "Material Issue"
    se.company = company
    se.remarks = tag
    added = 0
    for code, qty in consume.items():
        if qty <= 0:
            continue
        wh = _issue_warehouse(code, company)
        if not wh:
            continue
        key = "t_warehouse" if receipt else "s_warehouse"
        se.append("items", {"item_code": code, "qty": qty, key: wh})
        added += 1
    if not added:
        return
    se.flags.ignore_permissions = True
    se.insert(ignore_permissions=True)
    se.submit()


def deduct_kot_recipe_stock(kot_doc, method=None):
    """Called when a KOT is fired (dish sent to kitchen / made): consume the raw
    materials for the items on THIS ticket. Each KOT holds only the newly-fired
    quantities, so deducting per-KOT never double-counts across re-fires.
    Best-effort — a problem never blocks the kitchen ticket."""
    try:
        if not frappe.db.has_column("Item", "custom_recipe"):
            return
        rows = [dict(item=i.item, quantity=i.quantity)
                for i in kot_doc.get("kot_items", [])]
        consume = _consume_for_items(rows, "quantity")
        _apply_consume(consume, _recipe_company(kot_doc),
                       "recipe-kot:{0}".format(kot_doc.name))
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Recipe KOT deduct failed")


def restore_kot_recipe_stock(kot_doc, method=None):
    """Called when a cancel-KOT is fired: add back the raw materials for the
    cancelled quantities via a Material Receipt. Best-effort."""
    try:
        if not frappe.db.has_column("Item", "custom_recipe"):
            return
        rows = [dict(item=i.item, cancelled_qty=i.get("cancelled_qty"))
                for i in kot_doc.get("kot_items", [])
                if flt(i.get("cancelled_qty")) > 0]
        consume = _consume_for_items(rows, "cancelled_qty")
        _apply_consume(consume, _recipe_company(kot_doc),
                       "recipe-kot-cancel:{0}".format(kot_doc.name),
                       receipt=True)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Recipe KOT restore failed")
