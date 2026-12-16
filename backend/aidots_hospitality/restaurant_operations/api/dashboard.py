"""Restaurant dashboard — a single aggregated snapshot for the Home screen.

Scoped to the session's ACTIVE OUTLET (branch): a specific branch filters every
figure by that branch (invoices by custom_restaurant, tables by restaurant, KOTs
by the invoice's branch); the manager's "All branches" view (outlet_filter None)
spans everything. Revenue mirrors the Sales-Report / shift-totals logic
(submitted POS Invoices + Sales Invoices, consolidation guarded).
"""

import frappe
from frappe.utils import flt, today, now, add_days, getdate


def _outlet():
    """Active branch to scope to, or None for all branches."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter
        return outlet_filter()
    except Exception:
        return None


# ── revenue helpers ─────────────────────────────────────────────────────────

def _gross_orders_between(s, e, r):
    """(gross, order_count) across POS + Sales invoices in [s, e], scoped to
    branch r (None = all). Sales Invoices are branch-less in the restaurant flow,
    so a branch scope restricts to POS Invoices."""
    pos_cond = " AND IFNULL(custom_restaurant,'') = %(r)s " if r else ""
    # Sales Invoices (restaurant credit/Udhari) are now branch-tagged via
    # custom_restaurant, so a branch scope filters them by that branch too. If
    # an older site lacks the column, fall back to excluding them (legacy).
    if r:
        if frappe.db.has_column("Sales Invoice", "custom_restaurant"):
            si_cond = " AND IFNULL(custom_restaurant,'') = %(r)s "
        else:
            si_cond = " AND 1=0 "
    else:
        si_cond = ""
    params = {"s": s, "e": e}
    if r:
        params["r"] = r
    row = frappe.db.sql(
        """
        SELECT COALESCE(SUM(CASE WHEN is_return=0 THEN grand_total END),0) AS gross,
               COALESCE(SUM(CASE WHEN is_return=0 THEN 1 END),0)           AS orders
        FROM (
          SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, is_return FROM `tabPOS Invoice`
          WHERE docstatus=1 AND IFNULL(consolidated_invoice,'')='' {pos_cond}
            AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, is_return FROM `tabSales Invoice`
          WHERE docstatus=1 AND IFNULL(is_consolidated,0)=0 {si_cond}
            AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
        ) t
        """.format(pos_cond=pos_cond, si_cond=si_cond),
        params,
        as_dict=True,
    )[0]
    return flt(row["gross"]), int(row["orders"] or 0)


def _day_bounds(date_str):
    return date_str + " 00:00:00", date_str + " 23:59:59"


def _pct_change(cur, prev):
    if not prev:
        return None
    return round((cur - prev) / prev * 100.0, 1)


def _revenue_series(r, days=7):
    series = []
    for i in range(days - 1, -1, -1):
        d = add_days(today(), -i)
        s, e = _day_bounds(str(d))
        gross, _ = _gross_orders_between(s, e, r)
        series.append({
            "date": str(d),
            "label": getdate(d).strftime("%a"),
            "amount": gross,
        })
    return series


def _top_items(r, limit=5):
    s, e = _day_bounds(today())
    cond = " AND IFNULL(pi.custom_restaurant,'') = %(r)s " if r else ""
    params = {"s": s, "e": e, "lim": int(limit)}
    if r:
        params["r"] = r
    rows = frappe.db.sql(
        """
        SELECT ii.item_name AS name,
               COALESCE(SUM(ii.qty),0)    AS qty,
               COALESCE(SUM(ii.amount),0) AS amount
        FROM `tabPOS Invoice Item` ii
        INNER JOIN `tabPOS Invoice` pi ON pi.name = ii.parent
        WHERE pi.docstatus=1 AND IFNULL(pi.consolidated_invoice,'')='' {cond}
          AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
        GROUP BY ii.item_name
        ORDER BY qty DESC, ii.item_name ASC
        LIMIT %(lim)s
        """.format(cond=cond),
        params,
        as_dict=True,
    )
    return [
        {"name": r2["name"], "qty": int(r2["qty"] or 0), "amount": flt(r2["amount"])}
        for r2 in rows
    ]


# ── other tiles ─────────────────────────────────────────────────────────────

def _active_orders(r):
    filters = {"docstatus": 0, "custom_restaurant_table": ["!=", ""]}
    if r:
        filters["custom_restaurant"] = r
    return frappe.db.count("POS Invoice", filters)


def _table_status(r):
    filters = {}
    if r:
        filters["restaurant"] = r
    rows = frappe.get_all("Restaurant Table", filters=filters,
                          fields=["status"], limit_page_length=0)
    total = len(rows)
    occupied = sum(1 for x in rows if x.status in ("Occupied", "Billing"))
    reserved = sum(1 for x in rows if x.status == "Reserved")
    free = sum(1 for x in rows if x.status == "Available")
    return {"total": total, "occupied": occupied, "reserved": reserved, "free": free}


def _pending_kot(r):
    try:
        from aidots_hospitality.restaurant_operations.doctype.kot.kot import get_pending_kots
        kots = get_pending_kots() or []
        inv_branch = {}
        count = 0
        for k in kots:
            if (k.get("order_status") or "") == "Ready":
                continue
            if r:
                inv = k.get("invoice")
                br = inv_branch.get(inv)
                if br is None:
                    br = frappe.db.get_value("POS Invoice", inv, "custom_restaurant") or ""
                    inv_branch[inv] = br
                if br != r:
                    continue
            count += 1
        return count
    except Exception:
        return 0


# ── per-branch breakdown (owner's "All branches" view) ──────────────────────

def _pending_kot_by_branch():
    """{branch: pending-KOT-count} in a SINGLE pass over the pending tickets, so
    the per-branch breakdown doesn't call get_pending_kots() once per branch."""
    res = {}
    try:
        from aidots_hospitality.restaurant_operations.doctype.kot.kot import get_pending_kots
        kots = get_pending_kots() or []
        inv_branch = {}
        for k in kots:
            if (k.get("order_status") or "") == "Ready":
                continue
            inv = k.get("invoice")
            br = inv_branch.get(inv)
            if br is None:
                br = frappe.db.get_value("POS Invoice", inv, "custom_restaurant") or ""
                inv_branch[inv] = br
            if br:
                res[br] = res.get(br, 0) + 1
    except Exception:
        pass
    return res


def _per_branch_stats():
    """Today's figures for EACH branch — only in the owner's All-branches view
    (active outlet == __all__ with >1 branch). Returns None otherwise, so the
    single-branch payload is unchanged. Busiest branch (live activity) first."""
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import (
            active_outlet, _accessible_outlets, _main_outlet, _ALL,
        )
    except Exception:
        return None
    try:
        if active_outlet() != _ALL:
            return None
    except Exception:
        return None
    branches = _accessible_outlets() or []
    if len(branches) <= 1:
        return None
    try:
        main = _main_outlet()
    except Exception:
        main = None
    t_s, t_e = _day_bounds(today())
    pend = _pending_kot_by_branch()
    out = []
    for b in branches:
        try:
            sales, orders = _gross_orders_between(t_s, t_e, b)
            avg = (sales / orders) if orders else 0.0
            tbl = _table_status(b)
            out.append({
                "name": b,
                "label": b,
                "is_main": (b == main),
                "sales": sales,
                "orders": orders,
                "avg": round(avg, 2),
                "active_orders": _active_orders(b),
                "pending_kot": int(pend.get(b, 0)),
                "tables_busy": tbl["occupied"],
                "tables_total": tbl["total"],
            })
        except Exception:
            continue
    out.sort(key=lambda x: (x["active_orders"], x["sales"]), reverse=True)
    return out


@frappe.whitelist()
def get_restaurant_dashboard():
    """One-shot snapshot for the restaurant Home dashboard, scoped to the active
    outlet (branch) — or all branches in the manager's consolidated view."""
    r = _outlet()
    t_s, t_e = _day_bounds(today())
    y_date = str(add_days(today(), -1))
    y_s, y_e = _day_bounds(y_date)

    today_sales, today_orders = _gross_orders_between(t_s, t_e, r)
    yest_sales, yest_orders = _gross_orders_between(y_s, y_e, r)

    today_avg = (today_sales / today_orders) if today_orders else 0.0
    yest_avg = (yest_sales / yest_orders) if yest_orders else 0.0

    tables = _table_status(r)

    payload = {
        "today_sales": today_sales,
        "today_orders": today_orders,
        "avg_value": round(today_avg, 2),
        "sales_change": _pct_change(today_sales, yest_sales),
        "orders_change": _pct_change(today_orders, yest_orders),
        "avg_change": _pct_change(today_avg, yest_avg),
        "active_orders": _active_orders(r),
        "reservations": tables["reserved"],
        "tables": tables,
        "pending_kot": _pending_kot(r),
        "revenue_series": _revenue_series(r, 7),
        "top_items": _top_items(r, 5),
        "outlet": r or "all",
        "currency": frappe.db.get_default("currency") or "INR",
        "as_of": now(),
    }

    # Whether this user is a multi-branch owner — so the Home dashboard shows the
    # outlet switcher (to reach "All branches") ONLY for them. Single-branch shops
    # get neither the switcher nor the breakdown, i.e. an unchanged dashboard.
    try:
        from aidots_hospitality.restaurant_operations.api.outlets import (
            _accessible_outlets, _is_owner,
        )
        payload["multi_branch"] = bool(
            _is_owner() and len(_accessible_outlets() or []) > 1)
    except Exception:
        payload["multi_branch"] = False

    # Owner's consolidated "All branches" view: attach a per-branch breakdown so
    # the Home dashboard can show company totals (above, already all-branches)
    # PLUS a comparison strip and one card per branch. None in single-branch
    # mode, so that payload — and the single-branch screen — are unchanged.
    per_branch = _per_branch_stats()
    if per_branch:
        payload["all_branches"] = True
        payload["branch_count"] = len(per_branch)
        payload["per_branch"] = per_branch

    return payload
