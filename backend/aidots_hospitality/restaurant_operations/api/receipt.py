import frappe
from frappe import _

PAID_STATES = ("Paid", "Consolidated", "Completed")


def _service_user():
    from aidots_hospitality.web_ordering import _service_user as su
    return su()


def _ensure_receipt_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    fields = {}
    if not frappe.db.has_column("POS Invoice", "custom_receipt_token"):
        fields.setdefault("POS Invoice", []).append({
            "fieldname": "custom_receipt_token", "label": "Receipt Token",
            "fieldtype": "Data", "read_only": 1,
        })
    if not frappe.db.has_column("Restaurant", "custom_google_review_url"):
        fields.setdefault("Restaurant", []).append({
            "fieldname": "custom_google_review_url", "label": "Google Review Link",
            "fieldtype": "Data",
        })
    if fields:
        try:
            create_custom_fields(fields, ignore_validate=True)
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()


def _mint_token(invoice_name):
    import secrets
    tok = frappe.db.get_value("POS Invoice", invoice_name, "custom_receipt_token")
    if not tok:
        tok = secrets.token_urlsafe(16)
        frappe.db.set_value("POS Invoice", invoice_name, "custom_receipt_token",
                            tok, update_modified=False)
        frappe.db.commit()
    return tok


@frappe.whitelist()
def get_receipt_link(invoice):
    if not invoice:
        frappe.throw(_("Missing invoice"))
    _ensure_receipt_fields()
    if not frappe.db.exists("POS Invoice", invoice):
        frappe.throw(_("Invoice not found"))
    tok = _mint_token(invoice)
    return {"token": tok, "path": "/receipt?r=" + tok}


def get_receipt_payload(token):
    if not token:
        return None
    if not frappe.db.has_column("POS Invoice", "custom_receipt_token"):
        return None
    name = frappe.db.get_value("POS Invoice", {"custom_receipt_token": token}, "name")
    if not name:
        return None
    inv = frappe.get_doc("POS Invoice", name)

    items = [{
        "item_name": it.item_name,
        "qty": it.qty,
        "rate": it.rate,
        "amount": it.amount,
    } for it in inv.items]

    taxes = [{
        "description": t.description,
        "amount": t.tax_amount,
    } for t in (inv.get("taxes") or []) if t.tax_amount]

    payments = [{
        "mode": p.mode_of_payment,
        "amount": p.amount,
    } for p in inv.payments if p.amount]

    rest = inv.get("custom_restaurant")
    shop = {}
    if rest:
        cols = ["address_line_1", "phone", "gstin", "tax_id"]
        if frappe.db.has_column("Restaurant", "custom_google_review_url"):
            cols.append("custom_google_review_url")
        if frappe.db.has_column("Restaurant", "custom_upi_id"):
            cols.append("custom_upi_id")
        shop = frappe.db.get_value("Restaurant", rest, cols, as_dict=True) or {}

    upi_id = (shop.get("custom_upi_id") or "").strip()
    if not upi_id and inv.get("pos_profile") and frappe.db.has_column("POS Profile", "custom_upi_id"):
        upi_id = frappe.db.get_value("POS Profile", inv.pos_profile, "custom_upi_id") or ""

    posting_time = str(inv.posting_time) if inv.posting_time else ""
    return {
        "bill_no": inv.name,
        "date": str(inv.posting_date),
        "time": posting_time[:5] if posting_time else "",
        "shop_name": rest or "",
        "address": shop.get("address_line_1") or "",
        "phone": shop.get("phone") or "",
        "gstin": shop.get("gstin") or shop.get("tax_id") or "",
        "google_review_url": shop.get("custom_google_review_url") or "",
        "upi_id": upi_id,
        "items": items,
        "taxes": taxes,
        "net_total": inv.net_total,
        "total_taxes": inv.total_taxes_and_charges,
        "discount": inv.discount_amount,
        "grand_total": inv.rounded_total or inv.grand_total,
        "payments": payments,
        "paid": inv.status in PAID_STATES,
        "currency": inv.currency or "INR",
    }


@frappe.whitelist()
def set_google_review_url(url=None):
    _ensure_receipt_fields()
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import current_outlet_for_write
        r = current_outlet_for_write()
    except Exception:
        r = None
    if not r:
        frappe.throw(_("No branch found for this shop"))
    frappe.db.set_value("Restaurant", r, "custom_google_review_url", (url or "").strip())
    frappe.db.commit()
    return {"google_review_url": (url or "").strip()}
