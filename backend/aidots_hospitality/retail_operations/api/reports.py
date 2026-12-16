import frappe
from frappe.utils import today, getdate, add_days


def _range(from_date, to_date):
    if not from_date:
        from_date = today()
    if not to_date:
        to_date = today()
    return from_date, to_date


def _fnum(rows, keys):
    for r in rows:
        for k in keys:
            if r.get(k) is not None:
                r[k] = float(r[k])
    return rows


@frappe.whitelist()
def get_sales_report(from_date=None, to_date=None):
    """One-shot retail sales report, fully aggregated from submitted POS Sales
    Invoices in the given date range (inclusive). Read-only.

    Sections: totals, per-item (qty+amount), per-category, per-payment-mode,
    per-cashier. Returns are netted into totals and excluded from the
    per-item / per-category best/least lists.
    """
    from_date, to_date = _range(from_date, to_date)
    values = {"fd": from_date, "td": to_date}

    # Branch scoping: when a specific outlet is active, limit the whole report to
    # that branch's sales. Empty for All-branches / single-branch shops.
    from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    if _br:
        values["r"] = _br
    _rc = " AND si.custom_restaurant = %(r)s " if _br else ""

    # Submitted invoices in range (POS + credit/Khata sales; returns flagged).
    inv_cond = ("si.docstatus = 1 "
                "AND si.posting_date BETWEEN %(fd)s AND %(td)s" + _rc)

    totals = frappe.db.sql(
        """
        SELECT
          COALESCE(SUM(CASE WHEN si.is_return=0 THEN IFNULL(NULLIF(si.rounded_total,0), si.grand_total) END),0) AS gross_sales,
          COALESCE(SUM(IFNULL(NULLIF(si.rounded_total,0), si.grand_total)),0)                                    AS net_sales,
          COALESCE(SUM(CASE WHEN si.is_return=1 THEN -IFNULL(NULLIF(si.rounded_total,0), si.grand_total) END),0)  AS returns_amount,
          COALESCE(SUM(CASE WHEN si.is_return=0 THEN 1 END),0)                AS invoice_count,
          COALESCE(SUM(si.total_taxes_and_charges),0)                         AS total_tax,
          COALESCE(SUM(si.discount_amount),0)                                 AS total_discount,
          COALESCE(SUM(si.outstanding_amount),0)                              AS outstanding
        FROM `tabSales Invoice` si
        WHERE {cond}
        """.format(cond=inv_cond),
        values, as_dict=True,
    )[0]

    # Per-item sales + cost. Cost basis is the item's PURCHASE price
    # (`last_purchase_rate`, set when a Purchase is recorded) × qty — NOT the
    # stock valuation, which for seeded/opening-stock items defaults to the
    # selling price and would wrongly show ~0 profit. Items with no purchase
    # (last_purchase_rate = 0) are treated as "cost missing".
    _cost = ("COALESCE(NULLIF(it.custom_cost_price,0), NULLIF(it.valuation_rate,0), it.last_purchase_rate, 0)"
             if frappe.db.has_column("Item", "custom_cost_price")
             else "COALESCE(it.last_purchase_rate, 0)")
    by_item = frappe.db.sql(
        """
        SELECT sii.item_code AS item_code,
               MAX(sii.item_name) AS item_name,
               SUM(sii.qty) AS qty,
               SUM(sii.amount) AS amount,
               SUM(sii.net_amount) AS net_amount,
               SUM(sii.qty * {cost}) AS cost,
               MAX({cost}) AS lpr
        FROM `tabSales Invoice Item` sii
        INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
        LEFT JOIN `tabItem` it ON it.name = sii.item_code
        WHERE {cond} AND si.is_return = 0
        GROUP BY sii.item_code
        ORDER BY qty DESC
        """.format(cond=inv_cond, cost=_cost),
        values, as_dict=True,
    )
    # Enrich each item with profit + margin. Items whose cost is 0 were never
    # purchased (no valuation), so their profit is unknown — flag them and
    # EXCLUDE them from the profit totals instead of counting full selling as
    # profit (which would overstate it).
    _sold_value = 0.0   # costed items only
    _total_cost = 0.0
    _missing_count = 0
    _missing_sold = 0.0
    for r in by_item:
        sold = float(r.get("net_amount") or 0)
        cost = float(r.get("cost") or 0)
        lpr = float(r.get("lpr") or 0)
        r["cost"] = cost
        # "Cost missing" = the item was never purchased (no purchase price on
        # record), regardless of any seeded stock valuation.
        missing = lpr <= 0.0001
        r["cost_missing"] = 1 if missing else 0
        if missing:
            r["profit"] = 0.0
            r["margin"] = 0.0
            _missing_count += 1
            _missing_sold += sold
        else:
            r["profit"] = sold - cost
            r["margin"] = (r["profit"] / sold * 100) if sold else 0.0
            _sold_value += sold
            _total_cost += cost
    profit = {
        "sold_value": _sold_value,
        "cost": _total_cost,
        "profit": _sold_value - _total_cost,
        "margin": ((_sold_value - _total_cost) / _sold_value * 100)
        if _sold_value else 0.0,
        "missing_count": _missing_count,
        "missing_sold": _missing_sold,
        "costed_count": len(by_item) - _missing_count,
        "item_count": len(by_item),
    }

    by_category = frappe.db.sql(
        """
        SELECT COALESCE(it.item_group, 'Uncategorized') AS category,
               SUM(sii.qty) AS qty,
               SUM(sii.amount) AS amount
        FROM `tabSales Invoice Item` sii
        INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
        LEFT JOIN `tabItem` it ON it.name = sii.item_code
        WHERE {cond} AND si.is_return = 0
        GROUP BY category
        ORDER BY amount DESC
        """.format(cond=inv_cond),
        values, as_dict=True,
    )

    # Payment Received = actual money collected in the range, by mode. This is
    # BOTH the POS invoice payments AND standalone Payment Entries (the paid-now
    # part of an Udhaar/credit sale and any Khata collection are Payment Entries,
    # not Sales Invoice Payment rows) — otherwise credit collections go missing.
    by_payment = frappe.db.sql(
        """
        SELECT mode, SUM(amt) AS amount FROM (
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabSales Invoice` si ON si.name = sip.parent
          WHERE si.docstatus = 1
            AND si.posting_date BETWEEN %(fd)s AND %(td)s {_rc}
          UNION ALL
          SELECT pe.mode_of_payment AS mode, pe.paid_amount AS amt
          FROM `tabPayment Entry` pe
          WHERE pe.docstatus = 1 AND pe.payment_type = 'Receive'
            AND pe.posting_date BETWEEN %(fd)s AND %(td)s
          UNION ALL
          SELECT 'Cash' AS mode, IFNULL(NULLIF(si.rounded_total,0), si.grand_total) AS amt
          FROM `tabSales Invoice` si
          WHERE si.docstatus = 1 AND si.is_return = 1
            AND si.posting_date BETWEEN %(fd)s AND %(td)s {_rc}
        ) t
        WHERE mode IS NOT NULL
        GROUP BY mode
        ORDER BY amount DESC
        """.format(_rc=_rc),
        values, as_dict=True,
    )

    by_cashier = frappe.db.sql(
        """
        SELECT
          CASE WHEN si.remarks LIKE 'Cashier: %%'
               THEN TRIM(SUBSTRING(si.remarks, 10))
               ELSE 'Unknown' END AS cashier,
          COALESCE(SUM(CASE WHEN si.is_return=0 THEN si.grand_total END),0) AS amount,
          COALESCE(SUM(CASE WHEN si.is_return=0 THEN 1 END),0)              AS orders
        FROM `tabSales Invoice` si
        WHERE {cond}
        GROUP BY cashier
        ORDER BY amount DESC
        """.format(cond=inv_cond),
        values, as_dict=True,
    )

    # Trend series for the chart. Granularity auto-picks by range length:
    #   single day  -> hourly bars over the active hours
    #   <= 62 days   -> one bar per calendar day (week / month views)
    #   longer       -> one bar per month (year view -> 12 bars)
    single_day = str(from_date) == str(to_date)
    span_days = (getdate(to_date) - getdate(from_date)).days
    series = []
    if single_day:
        granularity = "hour"
        rows = frappe.db.sql(
            """
            SELECT HOUR(si.posting_time) AS h,
                   COALESCE(SUM(CASE WHEN si.is_return=0 THEN si.grand_total END),0) AS amount
            FROM `tabSales Invoice` si
            WHERE {cond}
            GROUP BY HOUR(si.posting_time)
            """.format(cond=inv_cond), values, as_dict=True)
        hmap = {int(r["h"]): float(r["amount"] or 0)
                for r in rows if r["h"] is not None}
        if hmap:
            lo, hi = min(hmap), max(hmap)
            for h in range(lo, hi + 1):
                ap = "AM" if h < 12 else "PM"
                h12 = h % 12 or 12
                series.append({"label": "{}{}".format(h12, ap),
                               "amount": hmap.get(h, 0.0)})
    elif span_days <= 62:
        granularity = "day"
        rows = frappe.db.sql(
            """
            SELECT si.posting_date AS d,
                   COALESCE(SUM(CASE WHEN si.is_return=0 THEN si.grand_total END),0) AS amount
            FROM `tabSales Invoice` si
            WHERE {cond}
            GROUP BY si.posting_date
            """.format(cond=inv_cond), values, as_dict=True)
        dmap = {str(r["d"]): float(r["amount"] or 0) for r in rows}
        cur, end = getdate(from_date), getdate(to_date)
        guard = 0
        while cur <= end and guard < 400:
            key = str(cur)
            series.append({"label": cur.strftime("%d %b"),
                           "amount": dmap.get(key, 0.0)})
            cur = getdate(add_days(cur, 1))
            guard += 1
    else:
        granularity = "month"
        rows = frappe.db.sql(
            """
            SELECT DATE_FORMAT(si.posting_date, '%%Y-%%m-01') AS m,
                   COALESCE(SUM(CASE WHEN si.is_return=0 THEN si.grand_total END),0) AS amount
            FROM `tabSales Invoice` si
            WHERE {cond}
            GROUP BY DATE_FORMAT(si.posting_date, '%%Y-%%m-01')
            """.format(cond=inv_cond), values, as_dict=True)
        mmap = {str(r["m"]): float(r["amount"] or 0) for r in rows}
        cur = getdate(from_date).replace(day=1)
        end = getdate(to_date).replace(day=1)
        guard = 0
        while cur <= end and guard < 48:
            series.append({"label": cur.strftime("%b"),
                           "amount": mmap.get(str(cur), 0.0)})
            cur = cur.replace(year=cur.year + 1, month=1) \
                if cur.month == 12 else cur.replace(month=cur.month + 1)
            guard += 1

    return {
        "from_date": str(from_date),
        "to_date": str(to_date),
        "granularity": granularity,
        "series": series,
        "totals": {k: float(v or 0) for k, v in totals.items()},
        "profit": {k: float(v or 0) for k, v in profit.items()},
        "by_item": _fnum(
            by_item,
            ["qty", "amount", "net_amount", "cost", "profit", "margin", "lpr"]),
        "by_category": _fnum(by_category, ["qty", "amount"]),
        "by_payment": _fnum(by_payment, ["amount"]),
        "by_cashier": _fnum(by_cashier, ["amount", "orders"]),
    }



# ─── Restaurant reports (scoped to the active outlet / branch) ───────────────
# Each report filters POS Invoices by the session's active outlet (branch) via
# custom_restaurant; branch-less Sales Invoices / Payment Entries are excluded
# when scoped (restaurant sales are POS Invoices). All-branches => no filter.

def _report_outlet():
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


@frappe.whitelist()
def get_daily_sales_summary(date=None):
    from frappe.utils import flt, today, getdate
    r = _report_outlet()
    d = str(getdate(date)) if date else today()
    s, e = d + " 00:00:00", d + " 23:59:59"
    pos_c = " AND IFNULL(custom_restaurant,'') = %(r)s " if r else ""
    pi_c = " AND IFNULL(pi.custom_restaurant,'') = %(r)s " if r else ""
    excl = " AND 1=0 " if r else ""
    v = {"s": s, "e": e, "d": d}
    if r:
        v["r"] = r

    inv = frappe.db.sql((
        """
        SELECT
          COALESCE(SUM(CASE WHEN is_return=0 THEN grand_total END),0)          AS gross,
          COALESCE(SUM(CASE WHEN is_return=0 THEN net_total END),0)            AS net,
          COALESCE(SUM(total_taxes_and_charges),0)                             AS tax,
          COALESCE(SUM(CASE WHEN is_return=0 THEN discount_amount END),0)      AS discount,
          COALESCE(SUM(CASE WHEN is_return=0 THEN 1 END),0)                    AS orders,
          COALESCE(SUM(CASE WHEN is_return=1 THEN -grand_total END),0)         AS returns_amt
        FROM (
          SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, net_total, total_taxes_and_charges, discount_amount, is_return
          FROM `tabPOS Invoice`
          WHERE docstatus=1 AND IFNULL(consolidated_invoice,'')='' {pos_c}
            AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, net_total, total_taxes_and_charges, discount_amount, is_return
          FROM `tabSales Invoice`
          WHERE docstatus=1 AND IFNULL(is_consolidated,0)=0 {excl}
            AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
        ) t
        """
    ).format(pos_c=pos_c, excl=excl), v, as_dict=True)[0]

    pay = frappe.db.sql((
        """
        SELECT mode, SUM(amt) AS amount FROM (
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabPOS Invoice` pi ON pi.name = sip.parent
          WHERE sip.parenttype='POS Invoice' AND pi.docstatus=1
            AND IFNULL(pi.consolidated_invoice,'')='' {pi_c}
            AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabSales Invoice` si ON si.name = sip.parent
          WHERE sip.parenttype='Sales Invoice' AND si.docstatus=1
            AND IFNULL(si.is_consolidated,0)=0 {excl}
            AND TIMESTAMP(si.posting_date, si.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT pe.mode_of_payment AS mode, pe.paid_amount AS amt
          FROM `tabPayment Entry` pe
          WHERE pe.docstatus=1 AND pe.payment_type='Receive'
            AND pe.posting_date = %(d)s {excl}
          UNION ALL
          SELECT 'Cash' AS mode, -IFNULL(pi.change_amount,0) AS amt
          FROM `tabPOS Invoice` pi
          WHERE pi.docstatus=1 AND IFNULL(pi.consolidated_invoice,'')='' {pi_c}
            AND IFNULL(pi.change_amount,0) > 0
            AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT 'Cash' AS mode, -IFNULL(si.change_amount,0) AS amt
          FROM `tabSales Invoice` si
          WHERE si.docstatus=1 AND IFNULL(si.is_consolidated,0)=0 {excl}
            AND IFNULL(si.change_amount,0) > 0
            AND TIMESTAMP(si.posting_date, si.posting_time) BETWEEN %(s)s AND %(e)s
        ) t WHERE mode IS NOT NULL GROUP BY mode
        """
    ).format(pi_c=pi_c, excl=excl), v, as_dict=True)

    cash = card = upi = other = 0.0
    for row in pay:
        m = (row["mode"] or "").lower()
        a = flt(row["amount"])
        if "cash" in m:
            cash += a
        elif "card" in m:
            card += a
        elif "upi" in m or "phonepe" in m or "gpay" in m or "paytm" in m:
            upi += a
        else:
            other += a

    orders = int(inv["orders"] or 0)
    gross = flt(inv["gross"])
    tax = flt(inv["tax"])
    half = round(tax / 2.0, 2)
    return {
        "date": d, "orders": orders, "gross": gross,
        "discount": flt(inv["discount"]), "net": flt(inv["net"]),
        "tax_total": tax, "cgst": half, "sgst": half,
        "returns": flt(inv["returns_amt"]),
        "avg_bill": round(gross / orders, 2) if orders else 0.0,
        "payments": {"cash": cash, "card": card, "upi": upi, "other": other},
        "currency": frappe.db.get_default("currency") or "INR",
    }


@frappe.whitelist()
def get_payment_mode_report(from_date=None, to_date=None):
    from frappe.utils import flt, today, getdate
    r = _report_outlet()
    f = str(getdate(from_date)) if from_date else today()
    t = str(getdate(to_date)) if to_date else f
    s, e = f + " 00:00:00", t + " 23:59:59"
    pi_c = " AND IFNULL(pi.custom_restaurant,'') = %(r)s " if r else ""
    excl = " AND 1=0 " if r else ""
    v = {"s": s, "e": e, "f": f, "t": t}
    if r:
        v["r"] = r

    rows = frappe.db.sql((
        """
        SELECT mode, SUM(amt) AS amount, COUNT(*) AS cnt FROM (
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabPOS Invoice` pi ON pi.name = sip.parent
          WHERE sip.parenttype='POS Invoice' AND pi.docstatus=1
            AND IFNULL(pi.consolidated_invoice,'')='' {pi_c}
            AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabSales Invoice` si ON si.name = sip.parent
          WHERE sip.parenttype='Sales Invoice' AND si.docstatus=1
            AND IFNULL(si.is_consolidated,0)=0 {excl}
            AND TIMESTAMP(si.posting_date, si.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT pe.mode_of_payment AS mode, pe.paid_amount AS amt
          FROM `tabPayment Entry` pe
          WHERE pe.docstatus=1 AND pe.payment_type='Receive'
            AND pe.posting_date BETWEEN %(f)s AND %(t)s {excl}
          UNION ALL
          SELECT 'Cash' AS mode, -IFNULL(pi.change_amount,0) AS amt
          FROM `tabPOS Invoice` pi
          WHERE pi.docstatus=1 AND IFNULL(pi.consolidated_invoice,'')='' {pi_c}
            AND IFNULL(pi.change_amount,0) > 0
            AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT 'Cash' AS mode, -IFNULL(si.change_amount,0) AS amt
          FROM `tabSales Invoice` si
          WHERE si.docstatus=1 AND IFNULL(si.is_consolidated,0)=0 {excl}
            AND IFNULL(si.change_amount,0) > 0
            AND TIMESTAMP(si.posting_date, si.posting_time) BETWEEN %(s)s AND %(e)s
        ) x WHERE mode IS NOT NULL AND amt <> 0
        GROUP BY mode ORDER BY amount DESC
        """
    ).format(pi_c=pi_c, excl=excl), v, as_dict=True)

    total = sum(flt(x["amount"]) for x in rows)
    modes = []
    for x in rows:
        amt = flt(x["amount"])
        modes.append({"mode": x["mode"], "amount": amt, "count": int(x["cnt"] or 0),
                      "pct": round(amt / total * 100.0, 1) if total else 0.0})
    return {"from": f, "to": t, "total": total, "modes": modes,
            "currency": frappe.db.get_default("currency") or "INR"}


@frappe.whitelist()
def get_item_sales_report(from_date=None, to_date=None, limit=200):
    from frappe.utils import flt, today, getdate
    r = _report_outlet()
    f = str(getdate(from_date)) if from_date else today()
    t = str(getdate(to_date)) if to_date else f
    s, e = f + " 00:00:00", t + " 23:59:59"
    pi_c = " AND IFNULL(pi.custom_restaurant,'') = %(r)s " if r else ""
    v = {"s": s, "e": e, "lim": int(limit)}
    if r:
        v["r"] = r

    rows = frappe.db.sql((
        """
        SELECT item_name AS name,
               COALESCE(SUM(qty),0)    AS qty,
               COALESCE(SUM(amount),0) AS amount
        FROM (
          SELECT ii.item_name, ii.qty, ii.amount
          FROM `tabPOS Invoice Item` ii
          INNER JOIN `tabPOS Invoice` pi ON pi.name = ii.parent
          WHERE pi.docstatus=1 AND IFNULL(pi.consolidated_invoice,'')=''
            AND IFNULL(pi.is_return,0)=0 {pi_c}
            AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
        ) x
        GROUP BY item_name
        ORDER BY amount DESC
        LIMIT %(lim)s
        """
    ).format(pi_c=pi_c), v, as_dict=True)

    total_amount = sum(flt(x["amount"]) for x in rows)
    total_qty = sum(flt(x["qty"]) for x in rows)
    items = []
    for x in rows:
        amt = flt(x["amount"])
        items.append({"name": x["name"], "qty": flt(x["qty"]), "amount": amt,
                      "pct": round(amt / total_amount * 100.0, 1) if total_amount else 0.0})
    return {"from": f, "to": t, "total_amount": total_amount, "total_qty": total_qty,
            "items": items, "currency": frappe.db.get_default("currency") or "INR"}
