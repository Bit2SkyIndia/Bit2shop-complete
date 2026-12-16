import frappe
import json
from frappe.utils import flt


def _load(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


def _company_for(pos_profile=None, company=None):
    if company:
        return company
    if pos_profile:
        c = frappe.db.get_value("POS Profile", pos_profile, "company")
        if c:
            return c
    return frappe.defaults.get_user_default("Company") \
        or frappe.db.get_default("company") \
        or frappe.db.get_value("Company", {}, "name")


def _cash_account(company, mode_of_payment="Cash"):
    """Best-effort resolve the account money is received INTO."""
    acc = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )
    if acc:
        return acc
    for fld in ("default_cash_account", "default_bank_account"):
        acc = frappe.db.get_value("Company", company, fld)
        if acc:
            return acc
    # Fallback: any Cash ledger account for the company.
    return frappe.db.get_value(
        "Account",
        {"company": company, "account_type": "Cash", "is_group": 0},
        "name",
    )


# ---------------------------------------------------------------------------
# Credit (udhaar) sale
# ---------------------------------------------------------------------------
@frappe.whitelist()
def _khata_branch():
    """Active outlet (branch) to scope khata to, or None = All-branches / retail
    (one shared ledger)."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


def _ensure_khata_branch_fields():
    """custom_restaurant (branch) on Sales Invoice + Payment Entry, so credit
    sales and khata payments can be scoped per branch. Created once."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    made = False
    for dt in ("Sales Invoice", "Payment Entry", "Customer"):
        if not frappe.db.has_column(dt, "custom_restaurant"):
            try:
                create_custom_field(dt, {
                    "fieldname": "custom_restaurant",
                    "label": "Restaurant / Branch",
                    "fieldtype": "Data",
                    "read_only": 1,
                    "no_copy": 1,
                    "insert_after": "company",
                })
                made = True
            except Exception:
                pass
    if made:
        frappe.db.commit()


@frappe.whitelist()
def create_credit_sale(items, customer, pos_profile=None, paid_amount=0,
                       mode_of_payment="Cash", update_stock=1, cashier=None,
                       discount_amount=0, client_ref=None):
    """Create + submit a Sales Invoice on CREDIT (udhaar).

    Unlike create_pos_sale this is a regular (is_pos=0) invoice so it can carry
    an outstanding balance. If `paid_amount` > 0 a partial Payment Entry is
    recorded against it. Requires a real (non Walk-In) customer.

    `client_ref` is an app-generated idempotency key so an offline udhaar sale
    that is queued and retried on reconnect is not billed twice (see
    create_pos_sale). Stored in the invoice `po_no` field.
    """
    items = _load(items)
    if not customer or customer == "Walk-In Customer":
        frappe.throw("Select a customer to give udhaar (credit).")

    # Idempotency: a credit sale with this client_ref already posted -> return it.
    if client_ref:
        existing = frappe.db.get_value(
            "Sales Invoice", {"po_no": client_ref, "docstatus": 1}, "name")
        if existing:
            si = frappe.get_doc("Sales Invoice", existing)
            return {
                "name": si.name,
                "grand_total": si.grand_total,
                "outstanding_amount": si.outstanding_amount,
                "status": si.status,
                "duplicate": 1,
            }

    # A regular (is_pos=0) invoice does NOT auto-fill the item warehouse from the
    # POS Profile the way a POS invoice does, so with update_stock=1 ERPNext
    # demands a warehouse. Pull the shop's warehouse from the POS Profile.
    warehouse = frappe.db.get_value("POS Profile", pos_profile, "warehouse") \
        if pos_profile else None

    company = _company_for(pos_profile)
    currency = frappe.db.get_value("Company", company, "default_currency") \
        if company else None

    inv_items = []
    for i in items:
        it = {
            "item_code": i.get("item_code") or i.get("item"),
            "qty": i.get("qty", 1),
            "rate": i.get("rate", 0),
        }
        if i.get("gst_rate") is not None:
            it["gst_rate"] = i.get("gst_rate")
        if warehouse:
            it["warehouse"] = warehouse
        sn = i.get("serial_no") or i.get("serial_nos")
        if isinstance(sn, list):
            sn = chr(10).join([str(x).strip() for x in sn if str(x).strip()])
        if sn and frappe.db.get_value("Item", it["item_code"], "has_serial_no"):
            it["use_serial_batch_fields"] = 1
            it["serial_no"] = sn
        bn = i.get('batch_no')
        if not bn and frappe.db.get_value('Item', it['item_code'], 'has_batch_no'):
            from aidots_hospitality.retail_operations.api.sales import _fefo_batch
            bn = _fefo_batch(it['item_code'], warehouse, float(it.get('qty') or 1))
        if bn:
            it['use_serial_batch_fields'] = 1
            it['batch_no'] = bn
        inv_items.append(it)

    # Inclusive per-item GST (retail MRP) — same treatment as a cash sale, so an
    # udhaar bill is just as GST-correct.
    from aidots_hospitality.retail_operations.api.gst import (
        apply_gst_to_lines, inclusive_gst_tax_row)
    any_gst = apply_gst_to_lines(company, inv_items)

    doc = {
        "doctype": "Sales Invoice",
        "customer": customer,
        "pos_profile": pos_profile,
        "is_pos": 0,                       # regular invoice -> allows outstanding
        "update_stock": int(update_stock or 0),
        "ignore_pricing_rule": 1,
        "items": inv_items,
    }
    if warehouse:
        doc["set_warehouse"] = warehouse
    if company:
        doc["company"] = company
    if cashier:
        doc["remarks"] = "Cashier: {}".format(cashier)
    if client_ref:
        doc["po_no"] = client_ref  # idempotency token (see docstring)
    if any_gst and company:
        row = inclusive_gst_tax_row(company)
        if row:
            doc["taxes"] = [row]
    # Bill-level discount on the credit sale — applied on Net Total so the
    # outstanding (udhaar) is on the discounted amount, not the MRP.
    disc = flt(discount_amount)
    if disc > 0:
        doc["apply_discount_on"] = "Net Total"
        doc["discount_amount"] = disc
    if currency:
        doc["currency"] = currency
        doc["conversion_rate"] = 1
        doc["selling_price_list"] = None
        doc["price_list_currency"] = currency
        doc["plc_conversion_rate"] = 1

    _ensure_khata_branch_fields()
    _kb = _khata_branch()
    if _kb:
        doc["custom_restaurant"] = _kb

    si = frappe.get_doc(doc)
    si.validate_stock_availablility = lambda: None
    si.insert(ignore_permissions=True)
    # F44: block an udhaar sale that would push the customer over their credit limit.
    _limit = _credit_limit(customer, company)
    if _limit > 0:
        current = flt(frappe.db.sql(
            "SELECT COALESCE(SUM(outstanding_amount),0) FROM `tabSales Invoice` "
            "WHERE customer=%s AND docstatus=1 AND outstanding_amount>0 AND company=%s",
            (customer, company))[0][0])
        new_due = current + flt(si.grand_total) - flt(paid_amount)
        if new_due > _limit + 0.01:
            frappe.throw(
                "Credit limit Rs.{:.0f} would be exceeded (new due Rs.{:.0f}). "
                "Collect a payment or raise the limit.".format(_limit, new_due))
    si.submit()
    frappe.db.commit()

    paid = flt(paid_amount)
    if paid > 0:
        try:
            record_khata_payment(customer, paid, mode_of_payment=mode_of_payment,
                                 company=company, against_invoice=si.name)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "khata partial payment failed")

    si.reload()
    return {
        "name": si.name,
        "grand_total": si.grand_total,
        "outstanding_amount": si.outstanding_amount,
        "status": si.status,
    }


# ---------------------------------------------------------------------------
# Khata list — who owes money
# ---------------------------------------------------------------------------
@frappe.whitelist()
def get_khata_customers(company=None):
    company = _company_for(company=company)
    _ensure_khata_branch_fields()
    branch = _khata_branch()
    cond = "AND si.company = %(company)s" if company else ""
    if branch:
        cond += " AND si.custom_restaurant = %(branch)s"
    rows = frappe.db.sql(
        """
        SELECT si.customer AS customer,
               c.customer_name AS customer_name,
               c.mobile_no AS mobile_no,
               SUM(si.outstanding_amount) AS outstanding,
               MIN(si.due_date) AS oldest_due,
               MAX(si.posting_date) AS last_txn,
               SUM(CASE WHEN si.outstanding_amount > 0.01 THEN 1 ELSE 0 END) AS bills
        FROM `tabSales Invoice` si
        LEFT JOIN `tabCustomer` c ON c.name = si.customer
        WHERE si.docstatus = 1 {cond}
        GROUP BY si.customer
        HAVING outstanding > 0.01
        ORDER BY outstanding DESC
        """.format(cond=cond),
        {"company": company, "branch": branch},
        as_dict=True,
    )
    total = sum(flt(r["outstanding"]) for r in rows)
    # F44: attach each owing customer's credit limit (0 = no limit).
    for r in rows:
        r["credit_limit"] = _credit_limit(r["customer"], company)
    # Advances held = unallocated Receive payments (customer paid more than owed).
    _adv_cond = "AND pe.company = %(company)s" if company else ""
    if branch:
        _adv_cond += " AND pe.custom_restaurant = %(branch)s"
    advances = frappe.db.sql(
        "SELECT pe.party AS customer, c.customer_name AS customer_name, "
        "c.mobile_no AS mobile_no, SUM(pe.unallocated_amount) AS advance "
        "FROM `tabPayment Entry` pe "
        "LEFT JOIN `tabCustomer` c ON c.name = pe.party "
        "WHERE pe.docstatus=1 AND pe.payment_type='Receive' "
        "AND pe.party_type='Customer' AND pe.unallocated_amount > 0.01 "
        + _adv_cond +
        " GROUP BY pe.party HAVING advance > 0.01 ORDER BY advance DESC",
        {"company": company, "branch": branch}, as_dict=True)
    total_advance = sum(flt(a["advance"]) for a in advances)
    # On a concrete branch, also surface each customer's TOTAL across ALL branches
    # (so staff know the full picture even though only this branch's dues show).
    if branch and rows:
        allf = {"docstatus": 1}
        if company:
            allf["company"] = company
        amap = {}
        for r in frappe.get_all("Sales Invoice", filters=allf,
                                fields=["customer", "sum(outstanding_amount) as o"],
                                group_by="customer"):
            amap[r["customer"]] = flt(r["o"])
        for r in rows:
            r["outstanding_all"] = amap.get(r["customer"], flt(r["outstanding"]))
    return {
        "customers": rows,
        "total_outstanding": total,
        "count": len(rows),
        "advances": advances,
        "total_advance": total_advance,
    }


# ---------------------------------------------------------------------------
# Customer ledger — sales (owed) + payments (received), running balance
# ---------------------------------------------------------------------------
@frappe.whitelist()
def get_customer_ledger(customer, company=None):
    company = _company_for(company=company)
    _ensure_khata_branch_fields()
    branch = _khata_branch()
    inv_filters = {"customer": customer, "docstatus": 1}
    pay_filters = {"party_type": "Customer", "party": customer, "docstatus": 1}
    if company:
        inv_filters["company"] = company
        pay_filters["company"] = company
    if branch:
        inv_filters["custom_restaurant"] = branch
        pay_filters["custom_restaurant"] = branch

    invoices = frappe.get_all(
        "Sales Invoice",
        filters=inv_filters,
        fields=["name", "posting_date", "creation", "grand_total",
                "outstanding_amount", "status", "is_return"],
        order_by="posting_date asc, creation asc",
    )
    payments = frappe.get_all(
        "Payment Entry",
        filters=pay_filters,
        fields=["name", "posting_date", "creation", "paid_amount",
                "mode_of_payment"],
        order_by="posting_date asc, creation asc",
    )

    events = []
    for inv in invoices:
        amt = flt(inv["grand_total"])  # negative for returns
        events.append({
            "date": str(inv["posting_date"]),
            "creation": str(inv["creation"]),
            "type": "Return" if inv["is_return"] else "Sale",
            "ref": inv["name"],
            "amount": amt,          # +owed for a sale, -owed for a return
        })
    for p in payments:
        events.append({
            "date": str(p["posting_date"]),
            "creation": str(p["creation"]),
            "type": "Payment",
            "ref": p["name"],
            "mode": p.get("mode_of_payment"),
            "amount": -flt(p["paid_amount"]),   # reduces what's owed
        })

    events.sort(key=lambda e: (e["date"], e["creation"]))
    running = 0.0
    for e in events:
        running += e["amount"]
        e["balance"] = running

    outstanding = sum(flt(i["outstanding_amount"]) for i in invoices)
    return {
        "customer": customer,
        "entries": events,
        "outstanding": outstanding,
    }


# ---------------------------------------------------------------------------
# Record a payment against the khata (FIFO across outstanding invoices)
# ---------------------------------------------------------------------------
@frappe.whitelist()
def record_khata_payment(customer, amount, mode_of_payment="Cash",
                         company=None, against_invoice=None):
    from erpnext.accounts.party import get_party_account

    amount = flt(amount)
    if amount <= 0:
        frappe.throw("Enter a payment amount greater than zero.")
    company = _company_for(company=company)

    _ensure_khata_branch_fields()
    branch = _khata_branch()
    inv_f = {"customer": customer, "docstatus": 1,
             "outstanding_amount": [">", 0], "company": company}
    if branch:
        inv_f["custom_restaurant"] = branch
    invoices = frappe.get_all(
        "Sales Invoice",
        filters=inv_f,
        fields=["name", "grand_total", "outstanding_amount"],
        order_by="posting_date asc, creation asc",
    )
    # F43: pay the named bill first (e.g. the just-created udhaar bill), then FIFO.
    if against_invoice:
        invoices.sort(key=lambda r: 0 if r["name"] == against_invoice else 1)

    paid_from = get_party_account("Customer", customer, company)
    paid_to = _cash_account(company, mode_of_payment)

    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Receive"
    pe.company = company
    pe.party_type = "Customer"
    pe.party = customer
    pe.paid_amount = amount
    pe.received_amount = amount
    pe.mode_of_payment = mode_of_payment
    pe.paid_from = paid_from
    pe.paid_to = paid_to
    if branch:
        pe.custom_restaurant = branch

    remaining = amount
    for inv in invoices:
        if remaining <= 0.009:
            break
        alloc = min(remaining, flt(inv["outstanding_amount"]))
        pe.append("references", {
            "reference_doctype": "Sales Invoice",
            "reference_name": inv["name"],
            "total_amount": flt(inv["grand_total"]),
            "outstanding_amount": flt(inv["outstanding_amount"]),
            "allocated_amount": alloc,
        })
        remaining -= alloc

    # ERPNext Payment Entry.set_missing_values -> get_account_details calls
    # frappe.has_permission("Payment Entry", throw=True) (hardcoded; ignores
    # the doc ignore_permissions flag). POS cashier/staff roles lack Payment
    # Entry perm, so udhaar-with-cash / khata repayment raised PermissionError
    # ("Permission denied. Please login again."). Run the PE insert/submit
    # elevated to Administrator, then restore the real user.
    _real_user = frappe.session.user
    try:
        frappe.set_user("Administrator")
        pe.insert(ignore_permissions=True)
        pe.submit()
        frappe.db.commit()
    finally:
        frappe.set_user(_real_user)

    return {
        "name": pe.name,
        "paid": amount,
        "unallocated": max(0.0, remaining),
    }


def _ensure_customer_personal_fields():
    """Create custom Date of Birth / Anniversary fields on Customer (idempotent)."""
    made = False
    for fn, label in (("custom_date_of_birth", "Date of Birth"),
                      ("custom_anniversary", "Anniversary")):
        if not frappe.db.exists("Custom Field", "Customer-" + fn):
            cf = frappe.new_doc("Custom Field")
            cf.dt = "Customer"
            cf.fieldname = fn
            cf.label = label
            cf.fieldtype = "Date"
            cf.insert_after = "customer_group"
            cf.flags.ignore_permissions = True
            cf.insert(ignore_permissions=True)
            made = True
    if made:
        frappe.clear_cache(doctype="Customer")


@frappe.whitelist()
def create_shop_customer(customer_name, mobile=None, email=None,
                         gstin=None, customer_group=None, address=None,
                         city=None, state=None, pincode=None,
                         date_of_birth=None, anniversary=None):
    """Create (or reuse) a Customer for the POS app.

    The Customer doctype only grants `create` to Sales User / Sales Master
    Manager roles; shop users have POS roles instead, so a direct
    POST /api/resource/Customer fails with PermissionError. This whitelisted
    endpoint creates the Customer with ignore_permissions and fills
    customer_group + territory from sensible defaults so the insert never fails
    on missing masters. Reuses an existing match (id / name / mobile)."""
    name = (customer_name or "").strip()
    mobile = (mobile or "").strip()
    email = (email or "").strip()
    if not name:
        frappe.throw("Enter a customer name")

    _ensure_khata_branch_fields()
    _cb = _khata_branch()
    _bf = {"custom_restaurant": _cb} if _cb else {}
    # Match within THIS branch only. The same person at another branch is a
    # SEPARATE customer (duplicates across branches are allowed by design).
    existing = None
    if frappe.db.exists("Customer", name) and (
            not _cb or (frappe.db.get_value(
                "Customer", name, "custom_restaurant") or "") == _cb):
        existing = name
    if not existing:
        existing = frappe.db.get_value(
            "Customer", dict(_bf, customer_name=name), "name")
    if not existing and mobile:
        existing = frappe.db.get_value(
            "Customer", dict(_bf, mobile_no=mobile), "name")
    if existing:
        if mobile and not frappe.db.get_value("Customer", existing, "mobile_no"):
            frappe.db.set_value("Customer", existing, "mobile_no", mobile)
        if email and not frappe.db.get_value("Customer", existing, "email_id"):
            frappe.db.set_value("Customer", existing, "email_id", email)
        frappe.db.commit()
        return {"name": existing,
                "customer_name": frappe.db.get_value("Customer", existing, "customer_name") or existing,
                "duplicate": 1}

    group = "Individual" if frappe.db.exists("Customer Group", "Individual") else (
        frappe.db.get_value("Customer", "Walk-In Customer", "customer_group")
        or frappe.db.get_value("Customer Group", {"is_group": 0}, "name"))
    territory = (
        "India" if frappe.db.exists("Territory", "India")
        else frappe.db.get_value("Customer", "Walk-In Customer", "territory")
        or frappe.db.get_value("Territory", {"is_group": 0}, "name")
        or "All Territories")

    # --- Optional details (all best-effort; never block the core insert) ---
    _grp_in = (customer_group or "").strip()
    if _grp_in:
        try:
            if not frappe.db.exists("Customer Group", _grp_in):
                g = frappe.new_doc("Customer Group")
                g.customer_group_name = _grp_in
                g.parent_customer_group = (
                    frappe.db.get_value("Customer Group", {"is_group": 1}, "name")
                    or "All Customer Groups")
                g.is_group = 0
                g.flags.ignore_permissions = True
                g.insert(ignore_permissions=True)
            if frappe.db.exists("Customer Group", _grp_in):
                group = _grp_in
        except Exception:
            frappe.log_error(frappe.get_traceback(), "shop cust group")

    _gst = (gstin or "").strip().upper()
    _dob = (date_of_birth or "").strip()
    _anniv = (anniversary or "").strip()
    if _dob or _anniv:
        try:
            _ensure_customer_personal_fields()
        except Exception:
            frappe.log_error(frappe.get_traceback(), "ensure cust pers fields")

    c = frappe.new_doc("Customer")
    c.customer_name = name
    if _cb:
        c.custom_restaurant = _cb
    c.customer_group = group
    c.territory = territory
    if mobile:
        c.mobile_no = mobile
    if email:
        c.email_id = email
    if _gst:
        try:
            if frappe.db.has_column("Customer", "gstin"):
                c.gstin = _gst
            elif frappe.db.has_column("Customer", "tax_id"):
                c.tax_id = _gst
        except Exception:
            pass
    for _fn, _val in (("custom_date_of_birth", _dob), ("custom_anniversary", _anniv)):
        if _val:
            try:
                c.set(_fn, _val)
            except Exception:
                pass
    c.flags.ignore_permissions = True
    c.insert(ignore_permissions=True)

    # Billing address (separate Address doctype, linked) — best-effort.
    _addr = (address or "").strip()
    if _addr or (city or "").strip() or (pincode or "").strip():
        try:
            a = frappe.new_doc("Address")
            a.address_title = name
            a.address_type = "Billing"
            a.country = (frappe.db.get_default("country") or "India")
            a.address_line1 = _addr or name
            if (city or "").strip():
                a.city = city.strip()
            if (state or "").strip():
                a.state = state.strip()
            if (pincode or "").strip():
                a.pincode = (pincode or "").strip()
            if _gst and frappe.db.has_column("Address", "gstin"):
                a.gstin = _gst
            a.append("links", {"link_doctype": "Customer", "link_name": c.name})
            a.flags.ignore_permissions = True
            a.insert(ignore_permissions=True)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "shop cust address")

    frappe.db.commit()
    return {"name": c.name, "customer_name": c.customer_name}


# ---------------------------------------------------------------------------
# F44/F45 — credit limit helper + customer update endpoint (QA Phase 1)
# ---------------------------------------------------------------------------
def _credit_limit(customer, company):
    """Customer's credit limit (ERPNext built-in): company-wise child row first,
    then the legacy Customer.credit_limit field. 0 = no limit."""
    cl = frappe.db.get_value(
        "Customer Credit Limit",
        {"parent": customer, "company": company}, "credit_limit")
    if cl in (None, 0) and frappe.db.has_column("Customer", "credit_limit"):
        cl = frappe.db.get_value("Customer", customer, "credit_limit")
    return flt(cl)


@frappe.whitelist()
def get_customer_credit_limit(customer, company=None):
    """Return a customer's saved credit limit (0 = no limit). Prefills the
    Edit Customer dialog (the limit lives in a child table, not the list)."""
    company = company or _company_for()
    gst = None
    if frappe.db.has_column("Customer", "gstin"):
        gst = frappe.db.get_value("Customer", customer, "gstin")
    elif frappe.db.has_column("Customer", "tax_id"):
        gst = frappe.db.get_value("Customer", customer, "tax_id")
    dob = frappe.db.get_value("Customer", customer, "custom_date_of_birth") \
        if frappe.db.has_column("Customer", "custom_date_of_birth") else None
    anniv = frappe.db.get_value("Customer", customer, "custom_anniversary") \
        if frappe.db.has_column("Customer", "custom_anniversary") else None
    addr = {"address": None, "city": None, "state": None, "pincode": None}
    _lk = frappe.get_all("Dynamic Link", filters={
        "link_doctype": "Customer", "link_name": customer,
        "parenttype": "Address"}, pluck="parent")
    if _lk:
        a = frappe.db.get_value("Address", _lk[0],
            ["address_line1", "city", "state", "pincode"], as_dict=True)
        if a:
            addr = {"address": a.address_line1, "city": a.city,
                    "state": a.state, "pincode": a.pincode}
    return {
        "credit_limit": _credit_limit(customer, company),
        "customer_group": frappe.db.get_value("Customer", customer, "customer_group"),
        "gstin": gst,
        "date_of_birth": str(dob) if dob else None,
        "anniversary": str(anniv) if anniv else None,
        "address": addr["address"], "city": addr["city"],
        "state": addr["state"], "pincode": addr["pincode"],
    }


@frappe.whitelist()
def update_shop_customer(name, customer_name=None, mobile=None, email=None,
                         credit_limit=None, gstin=None, customer_group=None,
                         address=None, city=None, state=None, pincode=None,
                         date_of_birth=None, anniversary=None):
    """Update a Customer from the POS app (F45).

    A direct REST PUT on Customer fails for POS roles (Customer grants write
    only to Sales roles), so this whitelisted endpoint updates with
    ignore_permissions, scoped to the caller's branch.
    """
    name = (name or "").strip()
    if not name or not frappe.db.exists("Customer", name):
        frappe.throw("Customer not found")

    _ensure_khata_branch_fields()
    _cb = _khata_branch()
    if _cb:
        owner_branch = frappe.db.get_value(
            "Customer", name, "custom_restaurant") or ""
        if owner_branch and owner_branch != _cb:
            frappe.throw("This customer belongs to another branch")

    doc = frappe.get_doc("Customer", name)
    if mobile is not None:
        doc.mobile_no = (mobile or "").strip()
    if email is not None:
        doc.email_id = (email or "").strip()
    new_name = (customer_name or "").strip()
    name_changed = bool(new_name) and new_name != (doc.customer_name or "").strip()
    if new_name:
        doc.customer_name = new_name
    if credit_limit is not None and str(credit_limit).strip() != "":
        doc.set("credit_limits", [])
        doc.append("credit_limits", {"company": _company_for(),
                                     "credit_limit": flt(credit_limit)})
    # Optional details (best-effort; never block the core save).
    if customer_group is not None and str(customer_group).strip():
        _grp = str(customer_group).strip()
        try:
            if not frappe.db.exists("Customer Group", _grp):
                g = frappe.new_doc("Customer Group")
                g.customer_group_name = _grp
                g.parent_customer_group = (
                    frappe.db.get_value("Customer Group", {"is_group": 1}, "name")
                    or "All Customer Groups")
                g.is_group = 0
                g.flags.ignore_permissions = True
                g.insert(ignore_permissions=True)
            if frappe.db.exists("Customer Group", _grp):
                doc.customer_group = _grp
        except Exception:
            frappe.log_error(frappe.get_traceback(), "upd cust group")
    if gstin is not None and str(gstin).strip():
        _g = str(gstin).strip().upper()
        try:
            if frappe.db.has_column("Customer", "gstin"):
                doc.gstin = _g
            elif frappe.db.has_column("Customer", "tax_id"):
                doc.tax_id = _g
        except Exception:
            pass
    _dob = str(date_of_birth).strip() if (date_of_birth is not None and str(date_of_birth).strip()) else None
    _anniv = str(anniversary).strip() if (anniversary is not None and str(anniversary).strip()) else None
    if _dob or _anniv:
        try:
            _ensure_customer_personal_fields()
        except Exception:
            frappe.log_error(frappe.get_traceback(), "ensure pers (upd)")
    doc.flags.ignore_permissions = True
    doc.save(ignore_permissions=True)

    if name_changed and frappe.db.get_value("Customer", name, "customer_name") == new_name \
            and name != new_name and not frappe.db.exists("Customer", new_name):
        try:
            frappe.rename_doc("Customer", name, new_name,
                              ignore_permissions=True, merge=False)
            name = new_name
        except Exception:
            pass

    for _fn, _val in (("custom_date_of_birth", _dob), ("custom_anniversary", _anniv)):
        if _val and frappe.db.has_column("Customer", _fn):
            try:
                frappe.db.set_value("Customer", name, _fn, _val, update_modified=False)
            except Exception:
                pass
    # Billing address upsert (only when an address field was sent).
    if any(x is not None for x in (address, city, state, pincode)):
        _addr = (address or "").strip()
        _city = (city or "").strip()
        _state = (state or "").strip()
        _pin = (pincode or "").strip()
        if _addr or _city or _state or _pin:
            try:
                _lk = frappe.get_all("Dynamic Link", filters={
                    "link_doctype": "Customer", "link_name": name,
                    "parenttype": "Address"}, pluck="parent")
                if _lk:
                    a = frappe.get_doc("Address", _lk[0])
                else:
                    a = frappe.new_doc("Address")
                    a.address_title = frappe.db.get_value("Customer", name, "customer_name") or name
                    a.address_type = "Billing"
                    a.country = (frappe.db.get_default("country") or "India")
                    a.append("links", {"link_doctype": "Customer", "link_name": name})
                if _addr:
                    a.address_line1 = _addr
                elif not _lk:
                    a.address_line1 = name
                if _city:
                    a.city = _city
                if _state:
                    a.state = _state
                if _pin:
                    a.pincode = _pin
                a.flags.ignore_permissions = True
                a.save(ignore_permissions=True)
            except Exception:
                frappe.log_error(frappe.get_traceback(), "upd cust address")

    frappe.db.commit()
    return {
        "name": name,
        "customer_name": frappe.db.get_value("Customer", name, "customer_name") or name,
    }
