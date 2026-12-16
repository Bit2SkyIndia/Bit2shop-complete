import frappe
from frappe.utils import flt, today, add_days, getdate
from aidots_hospitality.restaurant_operations.api.outlets import outlet_filter


# ---------------------------------------------------------------------------
# Retail sales in EasyPOS are recorded as EITHER a POS Invoice OR a Sales
# Invoice (is_pos). The dashboard must count both, de-duplicating any POS
# Invoice that was consolidated into a Sales Invoice — the exact union the
# daily-sales-summary report uses. Querying only `tabPOS Invoice` made the
# dashboard read 0 on shops that bill as Sales Invoices (e.g. ACC-SINV-*).
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_retail_dashboard(warehouse=None, from_date=None, to_date=None):
    """Get aggregated retail metrics for the dashboard (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    # Total sales (non-returns), union of POS Invoice + Sales Invoice.
    sales = frappe.db.sql(
        f"""
        SELECT
            COUNT(*) as total_invoices,
            COALESCE(SUM(grand_total), 0) as total_revenue,
            COALESCE(SUM(net_total), 0) as net_revenue,
            COALESCE(SUM(total_taxes_and_charges), 0) as total_tax,
            COALESCE(SUM(discount_amount), 0) as total_discount,
            COALESCE(AVG(grand_total), 0) as avg_order_value
        FROM (
            SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total,
                   net_total, total_taxes_and_charges, discount_amount
            FROM `tabPOS Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(consolidated_invoice,'') = ''
              AND posting_date BETWEEN %s AND %s {_RC}
            UNION ALL
            SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total,
                   net_total, total_taxes_and_charges, discount_amount
            FROM `tabSales Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(is_consolidated,0) = 0
              AND posting_date BETWEEN %s AND %s {_RC}
        ) t
        """,
        (from_date, to_date, from_date, to_date),
        as_dict=True,
    )[0]

    # Returns
    returns = frappe.db.sql(
        f"""
        SELECT
            COUNT(*) as total_returns,
            COALESCE(ABS(SUM(grand_total)), 0) as returns_amount
        FROM (
            SELECT grand_total FROM `tabPOS Invoice`
            WHERE docstatus = 1 AND is_return = 1
              AND IFNULL(consolidated_invoice,'') = ''
              AND posting_date BETWEEN %s AND %s {_RC}
            UNION ALL
            SELECT grand_total FROM `tabSales Invoice`
            WHERE docstatus = 1 AND is_return = 1
              AND IFNULL(is_consolidated,0) = 0
              AND posting_date BETWEEN %s AND %s {_RC}
        ) t
        """,
        (from_date, to_date, from_date, to_date),
        as_dict=True,
    )[0]

    returns_rate = 0
    if sales.total_invoices > 0:
        returns_rate = (returns.total_returns / sales.total_invoices) * 100

    # Today's sales
    today_sales = frappe.db.sql(
        f"""
        SELECT
            COUNT(*) as invoice_count,
            COALESCE(SUM(grand_total), 0) as revenue
        FROM (
            SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total
            FROM `tabPOS Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(consolidated_invoice,'') = ''
              AND posting_date = %s {_RC}
            UNION ALL
            SELECT IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total
            FROM `tabSales Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(is_consolidated,0) = 0
              AND posting_date = %s {_RC}
        ) t
        """,
        (today(), today()),
        as_dict=True,
    )[0]

    # Loyalty points
    loyalty = frappe.db.sql(
        """
        SELECT
            COALESCE(SUM(CASE WHEN loyalty_points > 0 THEN loyalty_points ELSE 0 END), 0) as points_earned,
            COALESCE(SUM(CASE WHEN loyalty_points < 0 THEN ABS(loyalty_points) ELSE 0 END), 0) as points_redeemed
        FROM `tabLoyalty Point Entry`
        WHERE posting_date BETWEEN %s AND %s
        """,
        (from_date, to_date),
        as_dict=True,
    )[0]

    # Active / parked orders (unsubmitted POS + Sales invoices).
    active_orders = frappe.db.sql(
        """
        SELECT COUNT(*) FROM (
            SELECT name FROM `tabPOS Invoice` WHERE docstatus = 0
            UNION ALL
            SELECT name FROM `tabSales Invoice` WHERE docstatus = 0 AND is_pos = 1
        ) t
        """
    )[0][0] or 0

    # Low stock + out-of-stock count for the ACTIVE branch. No warehouse param
    # needed (sum stock across warehouses per item). Counts items that are OUT
    # of stock OR at/below their reorder level, scoped to this branch's items.
    _lsb = (" AND i.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    low_stock_count = frappe.db.sql(
        """
        SELECT COUNT(*) FROM (
            SELECT i.name,
                   COALESCE(SUM(b.actual_qty), 0) AS qty,
                   (SELECT MAX(ir.warehouse_reorder_level)
                      FROM `tabItem Reorder` ir WHERE ir.parent = i.name) AS rl
            FROM `tabItem` i
            LEFT JOIN `tabBin` b ON b.item_code = i.name
            WHERE i.disabled = 0 AND i.is_stock_item = 1 {lsb}
            GROUP BY i.name
            HAVING qty <= 0 OR (rl IS NOT NULL AND rl > 0 AND qty <= rl)
        ) t
        """.format(lsb=_lsb),
    )[0][0] or 0

    return {
        "period": {"from_date": str(from_date), "to_date": str(to_date)},
        "sales": {
            "total_invoices": sales.total_invoices,
            "total_revenue": flt(sales.total_revenue, 2),
            "net_revenue": flt(sales.net_revenue, 2),
            "total_tax": flt(sales.total_tax, 2),
            "total_discount": flt(sales.total_discount, 2),
            "avg_order_value": flt(sales.avg_order_value, 2),
        },
        "today": {
            "invoice_count": today_sales.invoice_count,
            "revenue": flt(today_sales.revenue, 2),
        },
        "returns": {
            "total_returns": returns.total_returns,
            "returns_amount": flt(returns.returns_amount, 2),
            "returns_rate": flt(returns_rate, 1),
        },
        "loyalty": {
            "points_earned": flt(loyalty.points_earned),
            "points_redeemed": flt(loyalty.points_redeemed),
        },
        "inventory": {
            "low_stock_count": low_stock_count,
        },
        "active_orders": active_orders,
    }


@frappe.whitelist()
def get_category_sales(from_date=None, to_date=None, limit=6):
    """Revenue + qty grouped by item group (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    rows = frappe.db.sql(
        f"""
        SELECT
            item_group,
            SUM(qty) as total_qty,
            SUM(amount) as total_revenue,
            COUNT(DISTINCT parent) as order_count
        FROM (
            SELECT ii.qty, ii.amount, ii.parent, it.item_group
            FROM `tabPOS Invoice Item` ii
            JOIN `tabPOS Invoice` inv ON inv.name = ii.parent
            JOIN `tabItem` it ON it.name = ii.item_code
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.consolidated_invoice,'') = ''
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
            UNION ALL
            SELECT ii.qty, ii.amount, ii.parent, it.item_group
            FROM `tabSales Invoice Item` ii
            JOIN `tabSales Invoice` inv ON inv.name = ii.parent
            JOIN `tabItem` it ON it.name = ii.item_code
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.is_consolidated,0) = 0
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
        ) t
        GROUP BY item_group
        ORDER BY total_revenue DESC
        LIMIT %s
        """,
        (from_date, to_date, from_date, to_date, int(limit)),
        as_dict=True,
    )

    for r in rows:
        r.total_qty = flt(r.total_qty)
        r.total_revenue = flt(r.total_revenue, 2)

    return rows


@frappe.whitelist()
def get_top_selling_items(warehouse=None, from_date=None, to_date=None, limit=20):
    """Get top selling items by quantity and revenue (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    items = frappe.db.sql(
        f"""
        SELECT
            item_code,
            item_name,
            SUM(qty) as total_qty,
            SUM(amount) as total_revenue,
            COUNT(DISTINCT parent) as order_count,
            AVG(rate) as avg_rate
        FROM (
            SELECT si.item_code, si.item_name, si.qty, si.amount, si.rate, si.parent
            FROM `tabPOS Invoice Item` si
            JOIN `tabPOS Invoice` inv ON inv.name = si.parent
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.consolidated_invoice,'') = ''
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
            UNION ALL
            SELECT si.item_code, si.item_name, si.qty, si.amount, si.rate, si.parent
            FROM `tabSales Invoice Item` si
            JOIN `tabSales Invoice` inv ON inv.name = si.parent
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.is_consolidated,0) = 0
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
        ) t
        GROUP BY item_code, item_name
        ORDER BY total_revenue DESC
        LIMIT %s
        """,
        (from_date, to_date, from_date, to_date, int(limit)),
        as_dict=True,
    )

    for item in items:
        item.total_qty = flt(item.total_qty)
        item.total_revenue = flt(item.total_revenue, 2)
        item.avg_rate = flt(item.avg_rate, 2)

    return items


@frappe.whitelist()
def get_sales_by_payment_mode(from_date=None, to_date=None):
    """Get sales breakdown by payment mode (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    modes = frappe.db.sql(
        f"""
        SELECT
            mode_of_payment,
            COUNT(*) as transaction_count,
            SUM(amount) as total_amount
        FROM (
            SELECT p.mode_of_payment, p.amount
            FROM `tabSales Invoice Payment` p
            JOIN `tabPOS Invoice` inv ON inv.name = p.parent
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.consolidated_invoice,'') = ''
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
            UNION ALL
            SELECT p.mode_of_payment, p.amount
            FROM `tabSales Invoice Payment` p
            JOIN `tabSales Invoice` inv ON inv.name = p.parent
            WHERE inv.docstatus = 1 AND inv.is_return = 0
              AND IFNULL(inv.is_consolidated,0) = 0
              AND inv.posting_date BETWEEN %s AND %s {_RCI}
        ) t
        GROUP BY mode_of_payment
        ORDER BY total_amount DESC
        """,
        (from_date, to_date, from_date, to_date),
        as_dict=True,
    )

    total = sum(flt(m.total_amount) for m in modes)
    for m in modes:
        m.total_amount = flt(m.total_amount, 2)
        m.percentage = flt((flt(m.total_amount) / total * 100) if total > 0 else 0, 1)

    return modes


@frappe.whitelist()
def get_sales_trend(from_date=None, to_date=None, group_by="day"):
    """Get sales trend over time (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    if group_by == "week":
        date_format = "YEARWEEK(posting_date)"
        label_format = "CONCAT('W', WEEK(posting_date))"
    elif group_by == "month":
        date_format = "DATE_FORMAT(posting_date, '%%Y-%%m')"
        label_format = "DATE_FORMAT(posting_date, '%%b %%Y')"
    else:
        date_format = "posting_date"
        label_format = "DATE_FORMAT(posting_date, '%%d %%b')"

    trend = frappe.db.sql(
        """
        SELECT
            {date_format} as period_key,
            {label_format} as period_label,
            COUNT(*) as invoice_count,
            COALESCE(SUM(grand_total), 0) as revenue,
            COALESCE(SUM(net_total), 0) as net_revenue
        FROM (
            SELECT posting_date,
                   IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, net_total
            FROM `tabPOS Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(consolidated_invoice,'') = ''
              AND posting_date BETWEEN %s AND %s {rc}
            UNION ALL
            SELECT posting_date,
                   IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, net_total
            FROM `tabSales Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(is_consolidated,0) = 0
              AND posting_date BETWEEN %s AND %s {rc}
        ) t
        GROUP BY period_key, period_label
        ORDER BY period_key
        """.format(date_format=date_format, label_format=label_format, rc=_RC),
        (from_date, to_date, from_date, to_date),
        as_dict=True,
    )

    for entry in trend:
        entry.revenue = flt(entry.revenue, 2)
        entry.net_revenue = flt(entry.net_revenue, 2)

    return trend


@frappe.whitelist()
def get_stock_movement(warehouse, from_date=None, to_date=None, limit=50):
    """Get stock movement summary from Stock Ledger Entry."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    movements = frappe.db.sql(
        """
        SELECT
            sle.item_code,
            i.item_name,
            i.item_group,
            SUM(CASE WHEN sle.actual_qty > 0 THEN sle.actual_qty ELSE 0 END) as qty_in,
            SUM(CASE WHEN sle.actual_qty < 0 THEN ABS(sle.actual_qty) ELSE 0 END) as qty_out,
            SUM(sle.actual_qty) as net_qty,
            b.actual_qty as current_stock
        FROM `tabStock Ledger Entry` sle
        JOIN `tabItem` i ON i.name = sle.item_code
        LEFT JOIN `tabBin` b ON b.item_code = sle.item_code AND b.warehouse = sle.warehouse
        WHERE sle.warehouse = %s
          AND sle.posting_date BETWEEN %s AND %s
          AND sle.is_cancelled = 0
        GROUP BY sle.item_code, i.item_name, i.item_group, b.actual_qty
        ORDER BY qty_out DESC
        LIMIT %s
        """,
        (warehouse, from_date, to_date, int(limit)),
        as_dict=True,
    )

    for m in movements:
        m.qty_in = flt(m.qty_in)
        m.qty_out = flt(m.qty_out)
        m.net_qty = flt(m.net_qty)
        m.current_stock = flt(m.current_stock)

    return movements


@frappe.whitelist()
def get_customer_purchase_frequency(from_date=None, to_date=None, limit=20):
    """Get customer purchase frequency and value (POS + Sales invoices)."""
    if not from_date:
        from_date = add_days(today(), -30)
    if not to_date:
        to_date = today()

    _br = None
    try:
        _br = outlet_filter()
    except Exception:
        _br = None
    _RC = (" AND custom_restaurant = " + frappe.db.escape(_br)) if _br else ""
    _RCI = (" AND inv.custom_restaurant = " + frappe.db.escape(_br)) if _br else ""

    customers = frappe.db.sql(
        f"""
        SELECT
            customer,
            customer_name,
            COUNT(*) as purchase_count,
            SUM(grand_total) as total_spent,
            AVG(grand_total) as avg_order_value,
            MAX(posting_date) as last_purchase
        FROM (
            SELECT customer, customer_name,
                   IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, posting_date
            FROM `tabPOS Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(consolidated_invoice,'') = ''
              AND posting_date BETWEEN %s AND %s {_RC}
            UNION ALL
            SELECT customer, customer_name,
                   IFNULL(NULLIF(rounded_total,0), grand_total) AS grand_total, posting_date
            FROM `tabSales Invoice`
            WHERE docstatus = 1 AND is_return = 0
              AND IFNULL(is_consolidated,0) = 0
              AND posting_date BETWEEN %s AND %s {_RC}
        ) t
        GROUP BY customer, customer_name
        ORDER BY total_spent DESC
        LIMIT %s
        """,
        (from_date, to_date, from_date, to_date, int(limit)),
        as_dict=True,
    )

    for c in customers:
        c.total_spent = flt(c.total_spent, 2)
        c.avg_order_value = flt(c.avg_order_value, 2)
        c.last_purchase = str(c.last_purchase) if c.last_purchase else None

    return customers
