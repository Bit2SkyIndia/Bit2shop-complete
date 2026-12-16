import frappe

# ---------------------------------------------------------------------------
# GST setup for a retail shop (India). We do NOT depend on the India Compliance
# app; instead we provision the minimum ERPNext primitives ourselves so GST
# works on any plain erpnext site:
#
#   * Item.custom_gst_rate  (Float)  - the item's GST %  (0/5/12/18/28)
#   * Item.custom_hsn_code  (Data)   - the item's HSN code
#   * One "Output GST" tax account per company (under Duties and Taxes)
#   * Item Tax Templates "GST 0/5/12/18/28% - <abbr>" mapping rate -> account
#
# Prices are treated as GST-INCLUSIVE (retail MRP). At sale time each line gets
# its Item Tax Template and one inclusive (included_in_print_rate) tax row is
# added, so ERPNext splits the tax out of the inclusive rate item-wise.
#
# Everything here is idempotent and safe to call repeatedly.
# ---------------------------------------------------------------------------

GST_RATES = [0, 5, 12, 18, 28]
_ACCOUNT_NAME = "Output GST"


def _ensure_custom_fields():
    """Item.custom_gst_rate + Item.custom_hsn_code (site-wide, once)."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    fields = {
        "Item": [
            {
                "fieldname": "custom_gst_rate",
                "label": "GST Rate (%)",
                "fieldtype": "Float",
                "insert_after": "item_group",
                "default": 0,
            },
            {
                "fieldname": "custom_hsn_code",
                "label": "HSN Code",
                "fieldtype": "Data",
                "insert_after": "custom_gst_rate",
            },
        ]
    }
    create_custom_fields(fields, ignore_validate=True)


def _duties_and_taxes_parent(company):
    """Best group account to hang the Output GST account under."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    # Prefer the standard "Duties and Taxes" group.
    parent = frappe.db.get_value(
        "Account",
        {"company": company, "account_name": "Duties and Taxes", "is_group": 1},
        "name",
    )
    if parent:
        return parent
    # Fall back to the root Liability group.
    parent = frappe.db.get_value(
        "Account",
        {"company": company, "root_type": "Liability", "is_group": 1,
         "parent_account": ["in", ["", None]]},
        "name",
    )
    if parent:
        return parent
    # Last resort: any liability group.
    return frappe.db.get_value(
        "Account",
        {"company": company, "root_type": "Liability", "is_group": 1},
        "name",
    )


def _ensure_gst_account(company):
    """The single 'Output GST' tax account for this company. Returns its name."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    acc_name = "{} - {}".format(_ACCOUNT_NAME, abbr)
    if frappe.db.exists("Account", acc_name):
        return acc_name

    parent = _duties_and_taxes_parent(company)
    if not parent:
        frappe.throw("No liability group account found for {}".format(company))

    acc = frappe.get_doc({
        "doctype": "Account",
        "account_name": _ACCOUNT_NAME,
        "parent_account": parent,
        "company": company,
        "account_type": "Tax",
        "root_type": "Liability",
        "is_group": 0,
    })
    acc.insert(ignore_permissions=True)
    return acc.name


def _ensure_item_tax_templates(company, account):
    """One Item Tax Template per GST rate, mapping the rate -> Output GST."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    made = {}
    for rate in GST_RATES:
        title = "GST {}% - {}".format(int(rate), abbr)
        if not frappe.db.exists("Item Tax Template", title):
            doc = frappe.get_doc({
                "doctype": "Item Tax Template",
                "title": "GST {}%".format(int(rate)),
                "company": company,
                "taxes": [{
                    "tax_type": account,
                    "tax_rate": rate,
                }],
            })
            # Keep the deterministic "<title> - <abbr>" name.
            doc.insert(ignore_permissions=True)
        made[rate] = title
    return made


def ensure_gst_setup(company=None):
    """Idempotently provision GST for a company (or every India company).

    Returns {company: {rate: item_tax_template_name}}.
    """
    _ensure_custom_fields()

    companies = [company] if company else [
        c.name for c in frappe.get_all(
            "Company", filters={"country": "India"}, fields=["name"])
    ]
    if not companies:
        companies = [c.name for c in frappe.get_all("Company", fields=["name"])]

    out = {}
    for comp in companies:
        account = _ensure_gst_account(comp)
        out[comp] = _ensure_item_tax_templates(comp, account)
    frappe.db.commit()
    return out


def item_tax_template_for(company, rate):
    """Return the Item Tax Template name for (company, rate), provisioning if
    missing. `rate` is snapped to the nearest supported GST slab."""
    if rate is None:
        return None
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return None
    # Snap to the closest standard slab so odd values still resolve.
    slab = min(GST_RATES, key=lambda r: abs(r - rate))
    abbr = frappe.db.get_value("Company", company, "abbr")
    title = "GST {}% - {}".format(int(slab), abbr)
    if not frappe.db.exists("Item Tax Template", title):
        ensure_gst_setup(company)
    return title if frappe.db.exists("Item Tax Template", title) else None


def apply_gst_to_lines(company, lines, gst_overrides=None):
    """Set `item_tax_template` on each invoice line dict from the item's
    custom_gst_rate (or an explicit per-line `gst_rate`). Returns True if any
    line ended up taxable. Shared by cash / credit / return invoices so GST is
    applied identically everywhere.

    `lines` is a list of dicts, each with at least `item_code`. It is mutated
    in place. `gst_overrides` is an optional {item_code: rate} to override.
    """
    if not company or not lines:
        return False
    codes = [ln.get("item_code") for ln in lines if ln.get("item_code")]
    rate_map = {}
    if codes:
        for r in frappe.get_all(
                "Item", filters={"name": ["in", codes]},
                fields=["name", "custom_gst_rate"]):
            rate_map[r["name"]] = r.get("custom_gst_rate") or 0
    if gst_overrides:
        rate_map.update(gst_overrides)

    any_gst = False
    for ln in lines:
        code = ln.get("item_code")
        try:
            rate = float(ln.get("gst_rate") if ln.get("gst_rate") is not None
                         else rate_map.get(code, 0) or 0)
        except (TypeError, ValueError):
            rate = 0
        # gst_rate is not a real Sales Invoice Item field; drop it.
        ln.pop("gst_rate", None)
        if rate > 0:
            tmpl = item_tax_template_for(company, rate)
            if tmpl:
                ln["item_tax_template"] = tmpl
                any_gst = True
    return any_gst


def inclusive_gst_tax_row(company):
    """The single Output GST tax row (rate 0 so only templated items are taxed,
    at their per-item rate). EXCLUSIVE: GST is ADDED on top of the item rate
    (item price is the base; customer pays price + GST). Returns None if no
    account exists."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    account = "{} - {}".format(_ACCOUNT_NAME, abbr)
    if not frappe.db.exists("Account", account):
        return None
    return {
        "charge_type": "On Net Total",
        "account_head": account,
        "description": "GST",
        "rate": 0,
        "included_in_print_rate": 0,  # exclusive — GST added on top of price
    }


@frappe.whitelist()
def setup_gst(company=None):
    """Whitelisted entry so the app/admin can trigger provisioning."""
    return ensure_gst_setup(company)


# ─── Shop-wide GST settings (manager-set from the app) ──────────────────────
# One GST % for the shop; the app auto-splits it into CGST + SGST (half each)
# via a Sales Taxes and Charges Template assigned to the POS Profile(s) and the
# Restaurant, so restaurant bills show CGST + SGST separately. GSTIN is stored on
# the Company and printed on the bill.

_GST_RATE_KEY = "pos_shop_gst_rate"       # the shop-wide GST %
_GST_INCL_KEY = "pos_shop_gst_inclusive"  # "1" = inclusive, "0" = exclusive


def _gst_company():
    c = frappe.get_all("Company", pluck="name", order_by="creation asc", limit=1)
    return c[0] if c else None


def _ensure_component_account(company, label):
    """A dedicated 'Output Tax CGST/SGST' account under Duties and Taxes."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    acc = "{} - {}".format(label, abbr)
    if frappe.db.exists("Account", acc):
        return acc
    parent = _duties_and_taxes_parent(company)
    if not parent:
        frappe.throw("No Duties and Taxes group for {}".format(company))
    doc = frappe.get_doc({
        "doctype": "Account", "account_name": label, "parent_account": parent,
        "company": company, "account_type": "Tax", "root_type": "Liability",
        "is_group": 0,
    })
    doc.flags.ignore_permissions = True
    doc.insert(ignore_permissions=True)
    return doc.name


def _ensure_gst_sales_template(company, rate, inclusive):
    """Sales Taxes and Charges Template 'GST X%' with two rows: CGST X/2 + SGST
    X/2. Rebuilt each time so a rate/inclusive change is reflected."""
    half = round(float(rate) / 2.0, 3)
    cgst = _ensure_component_account(company, "Output Tax CGST")
    sgst = _ensure_component_account(company, "Output Tax SGST")
    abbr = frappe.db.get_value("Company", company, "abbr")
    title = "GST {}%".format(int(rate))
    name = "{} - {}".format(title, abbr)
    if frappe.db.exists("Sales Taxes and Charges Template", name):
        d = frappe.get_doc("Sales Taxes and Charges Template", name)
        d.taxes = []
    else:
        d = frappe.new_doc("Sales Taxes and Charges Template")
        d.title = title
        d.company = company
    incl = 1 if inclusive else 0
    for acc, lbl in ((cgst, "CGST"), (sgst, "SGST")):
        d.append("taxes", {
            "charge_type": "On Net Total",
            "account_head": acc,
            "description": "{} @ {}%".format(lbl, half),
            "rate": half,
            "included_in_print_rate": incl,
        })
    d.flags.ignore_permissions = True
    d.save(ignore_permissions=True)
    return d.name


def _active_branch():
    """The concrete active outlet (Restaurant), or None for retail / All-branches."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


def _template_rate_incl(tmpl):
    """(rate %, inclusive) derived from a Sales Taxes and Charges Template: the
    sum of its CGST+SGST rows, and whether they are inclusive."""
    if not tmpl:
        return 0.0, False
    rows = frappe.get_all(
        "Sales Taxes and Charges",
        filters={"parent": tmpl,
                 "parenttype": "Sales Taxes and Charges Template"},
        fields=["rate", "included_in_print_rate"])
    rate = 0.0
    incl = False
    for r in rows:
        rate += float(r.get("rate") or 0)
        if int(r.get("included_in_print_rate") or 0):
            incl = True
    return round(rate, 6), incl


@frappe.whitelist()
def get_gst_settings():
    """GST %, inclusive flag and GSTIN for the GST screen. PER-BRANCH: derived
    from the ACTIVE outlet's Restaurant.default_tax_template + its GSTIN. Falls
    back to the site-wide default (retail / single-shop / All-branches)."""
    company = _gst_company()
    restaurant = _active_branch()
    rate = 0.0
    incl = False
    gstin = ""
    if restaurant:
        tmpl = frappe.db.get_value(
            "Restaurant", restaurant, "default_tax_template") \
            if frappe.db.has_column("Restaurant", "default_tax_template") else None
        rate, incl = _template_rate_incl(tmpl)
        if frappe.db.has_column("Restaurant", "gstin"):
            gstin = frappe.db.get_value("Restaurant", restaurant, "gstin") or ""
    else:
        try:
            rate = float(frappe.db.get_default(_GST_RATE_KEY) or 0)
        except Exception:
            rate = 0
        incl = (frappe.db.get_default(_GST_INCL_KEY) or "0") == "1"
    if not gstin and company:
        gstin = frappe.db.get_value("Company", company, "tax_id") or ""
    return {"gst_rate": rate, "inclusive": incl, "gstin": gstin or "",
            "slabs": [0, 5, 12, 18, 28]}


@frappe.whitelist()
def set_gst_settings(gst_rate=0, inclusive=0, gstin=None):
    """Manager sets the shop GST % (auto CGST+SGST split) + inclusive + GSTIN."""
    from aidots_hospitality.retail_operations.api.staff_perms import _require_manager
    _require_manager()
    try:
        rate = float(gst_rate or 0)
    except Exception:
        rate = 0
    incl = str(inclusive) in ("1", "true", "True")
    company = _gst_company()
    restaurant = _active_branch()
    has_tmpl_col = frappe.db.has_column("Restaurant", "default_tax_template")
    if restaurant and has_tmpl_col:
        # PER-BRANCH: apply the GST ONLY to the active outlet. GSTIN is stored on
        # the branch (Restaurant.gstin) so each branch prints its own. The cart
        # AND the invoice both read this branch's template, so they always match.
        if gstin is not None and frappe.db.has_column("Restaurant", "gstin"):
            g = (gstin or "").strip()
            frappe.db.set_value("Restaurant", restaurant, {"gstin": g, "tax_id": g})
        if rate > 0 and company:
            tmpl = _ensure_gst_sales_template(company, rate, incl)
            frappe.db.set_value("Restaurant", restaurant, "default_tax_template", tmpl)
        else:
            frappe.db.set_value("Restaurant", restaurant, "default_tax_template", None)
    else:
        # Retail / single-shop (no Restaurant): keep the old site-wide behaviour.
        frappe.db.set_default(_GST_RATE_KEY, rate)
        frappe.db.set_default(_GST_INCL_KEY, "1" if incl else "0")
        if gstin is not None and company:
            frappe.db.set_value("Company", company, "tax_id", (gstin or "").strip())
        if company:
            if rate > 0:
                tmpl = _ensure_gst_sales_template(company, rate, incl)
                for p in frappe.get_all("POS Profile", pluck="name"):
                    frappe.db.set_value("POS Profile", p, "taxes_and_charges", tmpl)
                for r in frappe.get_all("Restaurant", pluck="name"):
                    if has_tmpl_col:
                        frappe.db.set_value("Restaurant", r, "default_tax_template", tmpl)
            else:
                for p in frappe.get_all("POS Profile", pluck="name"):
                    frappe.db.set_value("POS Profile", p, "taxes_and_charges", None)
                for r in frappe.get_all("Restaurant", pluck="name"):
                    if has_tmpl_col:
                        frappe.db.set_value("Restaurant", r, "default_tax_template", None)
    # The POS cart computes GST PER ITEM from Item.custom_gst_rate, so mirror the
    # shop rate onto every item too. Without this, "No GST" (rate 0) at shop
    # level leaves items still taxed at their old per-item rate on the bill.
    if frappe.db.has_column("Item", "custom_gst_rate"):
        frappe.db.sql("update `tabItem` set custom_gst_rate=%s", (rate,))
    frappe.db.commit()
    return get_gst_settings()
