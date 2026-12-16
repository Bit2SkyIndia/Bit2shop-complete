import frappe
import json
from frappe.utils import now, time_diff_in_seconds, today, flt


# ── Active-shift storage ────────────────────────────────────────────────────
# No POS Shift doctype exists on these retail sites, so the current open shift
# is persisted per-user as a small JSON default (same mechanism as the shop's
# low-stock threshold). It survives app restarts and is cleared on clock-out.
def _key():
    return "pos_shift_" + (frappe.session.user or "Guest")


def _load():
    raw = frappe.db.get_default(_key())
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _save(d):
    frappe.db.set_default(_key(), json.dumps(d))
    frappe.db.commit()


def _clear():
    frappe.db.set_default(_key(), "")
    frappe.db.commit()

# ── Closed-shift history (per user) ─────────────────────────────────────────
# Closed shifts used to be discarded on clock-out. We now keep the last 30 per
# user as a small JSON default so "Recent shifts" can list them (same storage
# mechanism as the active shift — no new doctype).
def _hist_key():
    return "pos_shift_hist_" + (frappe.session.user or "Guest")


def _load_history():
    raw = frappe.db.get_default(_hist_key())
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _append_history(entry):
    hist = _load_history()
    hist.insert(0, entry)  # newest first
    hist = hist[:30]       # keep only the last 30 shifts
    frappe.db.set_default(_hist_key(), json.dumps(hist, default=str))
    frappe.db.commit()


# ── Real totals from submitted Sales Invoices in the shift window ───────────
def _totals(clock_in, clock_out=None):
    """Live totals for the window [clock_in, clock_out|now]. Covers POS + credit
    (Khata) sales, with the cash/card/UPI split from invoice payments AND
    standalone Payment Entries (paid-now part of a credit sale + Khata
    collections), matching the Sales Report logic."""
    end = clock_out or now()
    v = {"s": clock_in, "e": end, "u": frappe.session.user}
    # `creation` (the moment the doc was rung up) is used as the shift boundary
    # for BOTH invoices and payments — it is the only time-precise field common
    # to Sales Invoice and Payment Entry (PE has no posting_time), so gross and
    # the cash/card split always cover the exact same window.
    inv = frappe.db.sql(
        """
        SELECT COALESCE(SUM(CASE WHEN is_return=0 THEN grand_total END),0) AS gross,
               COALESCE(SUM(CASE WHEN is_return=0 THEN net_total END),0)   AS net,
               COALESCE(SUM(total_taxes_and_charges),0)                    AS tax,
               COALESCE(SUM(CASE WHEN is_return=0 THEN 1 END),0)           AS orders
        FROM (
          SELECT grand_total, net_total, total_taxes_and_charges, is_return
          FROM `tabPOS Invoice`
          WHERE docstatus=1 AND IFNULL(consolidated_invoice,'')=''
            AND owner=%(u)s AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT grand_total, net_total, total_taxes_and_charges, is_return
          FROM `tabSales Invoice`
          WHERE docstatus=1 AND IFNULL(is_consolidated,0)=0
            AND owner=%(u)s AND TIMESTAMP(posting_date, posting_time) BETWEEN %(s)s AND %(e)s
        ) t
        """, v, as_dict=True)[0]

    pay = frappe.db.sql(
        """
        SELECT mode, SUM(amt) AS amount FROM (
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabPOS Invoice` pi ON pi.name = sip.parent
          WHERE sip.parenttype='POS Invoice' AND pi.docstatus=1
            AND IFNULL(pi.consolidated_invoice,'')=''
            AND pi.owner=%(u)s AND TIMESTAMP(pi.posting_date, pi.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT sip.mode_of_payment AS mode, sip.amount AS amt
          FROM `tabSales Invoice Payment` sip
          INNER JOIN `tabSales Invoice` si ON si.name = sip.parent
          WHERE sip.parenttype='Sales Invoice' AND si.docstatus=1
            AND IFNULL(si.is_consolidated,0)=0
            AND si.owner=%(u)s AND TIMESTAMP(si.posting_date, si.posting_time) BETWEEN %(s)s AND %(e)s
          UNION ALL
          SELECT pe.mode_of_payment AS mode, pe.paid_amount AS amt
          FROM `tabPayment Entry` pe
          WHERE pe.docstatus=1 AND pe.payment_type='Receive'
            AND pe.owner=%(u)s AND pe.creation BETWEEN %(s)s AND %(e)s
        ) t WHERE mode IS NOT NULL GROUP BY mode
        """, v, as_dict=True)

    cash = card = upi = other = 0.0
    for r in pay:
        m = (r["mode"] or "").lower()
        a = flt(r["amount"])
        if "cash" in m:
            cash += a
        elif "card" in m:
            card += a
        elif "upi" in m or "phonepe" in m or "gpay" in m or "paytm" in m:
            upi += a
        else:
            other += a

    return {
        "gross": flt(inv["gross"]), "net": flt(inv["net"]), "tax": flt(inv["tax"]),
        "orders": int(inv["orders"] or 0),
        "cash": cash, "card": card, "upi": upi,
        "other": upi + other,  # StaffShift has no UPI field -> shown under "Other"
    }


def _shift_dict(d, status):
    user = frappe.session.user
    full_name = frappe.db.get_value("User", user, "full_name") or user
    ci = d.get("clock_in")
    co = d.get("clock_out") if status == "Closed" else None
    t = _totals(ci, co)
    dur = 0
    try:
        dur = int(time_diff_in_seconds(co or now(), ci) // 60)
    except Exception:
        pass
    moves = d.get("cash_moves") or []
    cin = sum(flt(m.get("amount")) for m in moves if m.get("type") == "in")
    cout = sum(flt(m.get("amount")) for m in moves if m.get("type") == "out")
    return {
        "name": d.get("name"), "user": user, "user_name": full_name,
        "status": status, "clock_in": ci, "clock_out": co,
        "duration_minutes": dur, "pos_profile": d.get("pos_profile"),
        "branch": None, "restaurant": None,
        "total_orders": t["orders"], "gross_sales": t["gross"],
        "net_sales": t["net"], "total_tax": t["tax"],
        "total_card": t["card"], "total_cash": t["cash"],
        "total_other": t["other"], "total_tips": 0,
        "cash_in": cin, "cash_out": cout, "cash_moves": moves,
    }


# ── Whitelisted endpoints ───────────────────────────────────────────────────
@frappe.whitelist()
def get_active_shift():
    """The current open shift with LIVE totals, or none."""
    d = _load()
    active = _shift_dict(d, "Open") if (d and d.get("status") == "Open") else None
    return {"active_shift": active, "worked_today": [], "server_time": now()}


@frappe.whitelist()
def add_cash_move(amount, type="out", reason=""):
    """Record a cash paid-in or paid-out on the OPEN shift (a cash drop or a
    float top-up). Keeps "expected cash" correct at clock-out."""
    d = _load()
    if not d or d.get("status") != "Open":
        frappe.throw("No open shift to record cash against.")
    amt = flt(amount)
    if amt <= 0:
        frappe.throw("Amount must be greater than zero.")
    t = (type or "out").strip().lower()
    if t not in ("in", "out"):
        t = "out"
    moves = d.get("cash_moves") or []
    moves.append({"type": t, "amount": amt,
                  "reason": (reason or "").strip(), "at": now()})
    d["cash_moves"] = moves
    _save(d)
    return {"shift": _shift_dict(d, "Open")}


@frappe.whitelist()
def clock_in(**kwargs):
    """Open a shift (idempotent — returns the existing open shift if any)."""
    d = _load()
    if d and d.get("status") == "Open":
        return {"shift": _shift_dict(d, "Open")}
    d = {
        "name": "SHIFT-" + frappe.generate_hash(length=8).upper(),
        "clock_in": now(),
        "pos_profile": kwargs.get("pos_profile"),
        "status": "Open",
    }
    _save(d)
    return {"shift": _shift_dict(d, "Open")}


@frappe.whitelist()
def clock_out(**kwargs):
    """Close the open shift, snapshot its totals, and SAVE it to history.
    Optionally records the cash-drawer count (opening_float / counted_cash)
    sent from the clock-out sheet so the over/short is kept with the shift."""
    d = _load()
    if not d:
        d = {"name": kwargs.get("shift") or ("SHIFT-" + frappe.generate_hash(length=8).upper()),
             "clock_in": now(), "pos_profile": None}
    d["clock_out"] = now()
    d["status"] = "Closed"
    res = _shift_dict(d, "Closed")
    # Cash reconciliation snapshot (optional — absent for shops that skip it).
    try:
        opening = flt(kwargs.get("opening_float") or 0)
        res["opening_float"] = opening
        counted = kwargs.get("counted_cash")
        if counted is not None and str(counted).strip() != "":
            counted = flt(counted)
            expected = opening + flt(res.get("total_cash") or 0)
            res["counted_cash"] = counted
            res["cash_variance"] = counted - expected
    except Exception:
        pass
    _append_history(res)
    _clear()
    return {"status": "success", "shift": res}


@frappe.whitelist()
def get_shift_report(**kwargs):
    """StaffShift-shaped totals for the current shift (or today if none open)."""
    d = _load()
    if d:
        status = "Open" if d.get("status") == "Open" else "Closed"
        return _shift_dict(d, status)
    d2 = {"name": "TODAY", "clock_in": today() + " 00:00:00", "pos_profile": None}
    return _shift_dict(d2, "Closed")


@frappe.whitelist()
def get_my_shifts(limit=30):
    """Recent CLOSED shifts for the current user (newest first)."""
    try:
        limit = int(limit)
    except Exception:
        limit = 30
    return {"shifts": _load_history()[:limit]}


def _is_owner_or_manager():
    user = frappe.session.user
    if user == "Administrator":
        return True
    if "System Manager" in set(frappe.get_roles(user) or []):
        return True
    pos_role = (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()
    return pos_role in ("owner", "manager", "branch manager")


@frappe.whitelist()
def get_all_shifts(limit=100):
    """ALL staff's recent CLOSED shifts (owner/manager only) — for the
    per-staff over/short accountability report."""
    if not _is_owner_or_manager():
        frappe.throw("Only an owner or manager can view all staff shifts.",
                     frappe.PermissionError)
    try:
        limit = int(limit)
    except Exception:
        limit = 100
    rows = frappe.db.sql(
        """SELECT defvalue FROM `tabDefaultValue`
           WHERE parent='__default' AND defkey LIKE 'pos_shift_hist_%'""",
        as_dict=True)
    out = []
    for r in rows:
        try:
            lst = json.loads(r.get("defvalue") or "[]")
            if isinstance(lst, list):
                out.extend(lst)
        except Exception:
            pass
    # Also include shifts that are OPEN right now, so the owner sees who is
    # currently on shift (not only closed ones). Live totals for the current
    # user; a lightweight entry for other users (their totals need their own
    # invoice context, filled in once they clock out).
    act = frappe.db.sql(
        """SELECT defkey, defvalue FROM `tabDefaultValue`
           WHERE parent='__default' AND defkey LIKE 'pos_shift_%'
           AND defkey NOT LIKE 'pos_shift_hist_%'""",
        as_dict=True)
    for r in act:
        try:
            d = json.loads(r.get("defvalue") or "{}")
            if not isinstance(d, dict) or d.get("status") != "Open":
                continue
            u = (r.get("defkey") or "")[len("pos_shift_"):]
            if u == frappe.session.user:
                out.append(_shift_dict(d, "Open"))
            else:
                fn = frappe.db.get_value("User", u, "full_name") or u
                out.append({
                    "name": d.get("name"), "user": u, "user_name": fn,
                    "status": "Open", "clock_in": d.get("clock_in"),
                    "clock_out": None, "pos_profile": d.get("pos_profile"),
                    "total_orders": 0, "gross_sales": 0, "net_sales": 0,
                    "total_tax": 0, "total_card": 0, "total_cash": 0,
                    "total_other": 0, "total_tips": 0,
                })
        except Exception:
            pass
    out.sort(key=lambda x: str(x.get("clock_out") or x.get("clock_in") or ""),
             reverse=True)
    return {"shifts": out[:limit]}
