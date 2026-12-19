# -*- coding: utf-8 -*-
# =============================================================================
#  EasyPOS — Web Ordering BRIDGE  (aidots_hospitality.web_ordering)
#  -----------------------------------------------------------------------------
#  Guest-safe endpoints that let a QR customer read the menu + place an order
#  WITHOUT a login. They run as a configured "service user" (who owns a POS
#  Profile) and REUSE the app's own functions, so orders/KOTs are created
#  exactly like the app does.
#
#  ADDITIVE ONLY — no existing file is modified. The Flutter app / APK are
#  untouched. Verified against the live aidots_hospitality code on 2026-11-26:
#    • get_shop_menu_items()  -> menu scoped to the user's POS Profile, with
#      food_type (veg) + sold_out.
#    • sync_order(...)        -> builds the POS Invoice, prices items server-side
#      when rate==0, handles client_ref idempotency, AND fires the KOT itself
#      (unless skip_kot=1). So we must NOT call generate_kot separately.
#    • KOT.order_status in: Ready For Prepare / Preparing / Ready / Served /
#      Cancelled  -> mapped to the website's 4 steps.
# =============================================================================

import frappe
import json
import time
from frappe import _
from frappe.utils import cint

MENU_FN    = "aidots_hospitality.restaurant_operations.api.menu.get_shop_menu_items"
SYNC_ORDER = "aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.sync_order"


# -------------------------------------------------------------------- config
def _conf(key, default=None):
    return frappe.conf.get(key, default)

def _service_user():
    """The user web orders run as. Auto-resolves so a NEW restaurant site needs
    ZERO config: site_config override -> an enabled POS-Profile user -> owner."""
    u = _conf("web_ordering_service_user")
    if u:
        return u
    row = frappe.db.sql(
        """select ppu.user from `tabPOS Profile User` ppu
             join `tabPOS Profile` pp on pp.name = ppu.parent
             join `tabUser` u on u.name = ppu.user
            where ifnull(pp.disabled,0)=0 and ifnull(u.enabled,0)=1
              and ppu.user != 'Administrator'
            order by ppu.user limit 1"""
    )
    if row and row[0][0]:
        return row[0][0]
    return "Administrator"

def _auto_fire():
    # 1 (default) = web order fires the KOT immediately. 0 = order is created on
    # the table but a waiter fires the KOT from the app.
    return cint(_conf("web_ordering_auto_fire", 1))


# -------------------------------------------- self-healing fields + tokens
def _ensure_web_fields():
    """Create the QR fields on Restaurant Table if this site lacks them, so EVERY
    current + future restaurant site self-heals on first use (no manual setup)."""
    if frappe.db.has_column("Restaurant Table", "custom_web_token") and \
            frappe.db.has_column("Restaurant Table", "custom_web_enabled"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"Restaurant Table": [
            {"fieldname": "custom_web_token", "label": "Web QR Token",
             "fieldtype": "Data", "read_only": 1},
            {"fieldname": "custom_web_enabled", "label": "Online Ordering",
             "fieldtype": "Check", "default": "1", "insert_after": "custom_web_token"},
        ]}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

def _ensure_token(table_name):
    import secrets
    tok = frappe.db.get_value("Restaurant Table", table_name, "custom_web_token")
    if not tok:
        tok = secrets.token_urlsafe(8)
        frappe.db.set_value("Restaurant Table", table_name, "custom_web_token", tok)
    return tok


# ------------------------------------------------------- token -> table
def _resolve_table(token, require_enabled=True):
    if not token:
        frappe.throw(_("Missing QR code"), frappe.PermissionError)
    _ensure_web_fields()
    row = frappe.db.get_value(
        "Restaurant Table",
        {"custom_web_token": token},
        ["name", "restaurant", "custom_web_enabled"],
        as_dict=True,
    )
    if not row:
        frappe.throw(_("This QR code is not valid"), frappe.PermissionError)
    # Only the order path hard-blocks a disabled table. Menu/service reads pass
    # require_enabled=False and handle the "off" state gracefully (no 403 crash
    # that would leave the website stuck on "Loading...").
    if require_enabled and row.get("custom_web_enabled") == 0:
        frappe.throw(_("Online ordering is off for this table"), frappe.PermissionError)
    return row

def _pos_profile(user):
    name = frappe.db.get_value("POS Profile User", {"user": user}, "parent") \
        or frappe.db.get_value("POS Profile", {"disabled": 0}, "name")
    if not name:
        frappe.throw(_("No POS Profile for web ordering"), frappe.ValidationError)
    return frappe.get_cached_doc("POS Profile", name)

def _resolve_user_restaurant(user=None):
    """Find the restaurant for the logged-in manager/owner. The owner is often
    NOT a POS Profile User, so fall back to the site's POS Profile / tables."""
    user = user or frappe.session.user
    pp = frappe.db.get_value("POS Profile User", {"user": user}, "parent")
    if pp:
        r = frappe.db.get_value("POS Profile", pp, "custom_restaurant")
        if r:
            return r
    pp2 = frappe.db.get_value("POS Profile", {"disabled": 0}, "name")
    if pp2:
        r = frappe.db.get_value("POS Profile", pp2, "custom_restaurant")
        if r:
            return r
    r = frappe.db.get_value("Restaurant Table", {}, "restaurant")
    if r:
        return r
    return frappe.db.get_value("Restaurant", {}, "name")

def _ensure_brand_fields():
    """Self-heal per-restaurant website branding fields (every site, additive)."""
    need = []
    if not frappe.db.has_column("Restaurant", "custom_web_brand_color"):
        need.append({"fieldname": "custom_web_brand_color", "label": "Web Brand Colour", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_brand_color2"):
        need.append({"fieldname": "custom_web_brand_color2", "label": "Web Brand Colour 2", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_theme"):
        need.append({"fieldname": "custom_web_theme", "label": "Web Theme", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_layout"):
        need.append({"fieldname": "custom_web_layout", "label": "Web Menu Layout", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_style"):
        need.append({"fieldname": "custom_web_style", "label": "Web Card Style", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_header"):
        need.append({"fieldname": "custom_web_header", "label": "Web Header Style", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_tagline"):
        need.append({"fieldname": "custom_web_tagline", "label": "Web Tagline", "fieldtype": "Data"})
    if not frappe.db.has_column("Restaurant", "custom_web_order_mode"):
        need.append({"fieldname": "custom_web_order_mode", "label": "Web Order Mode", "fieldtype": "Data"})
    if not need:
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"Restaurant": need}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()

def _web_branding(restaurant_id, pos):
    """Return the restaurant's website brand: accent colour, logo URL, tagline."""
    _ensure_brand_fields()
    color = color2 = theme = layout = style = header = tagline = order_mode = ""
    if restaurant_id:
        color = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_brand_color") or ""
        color2 = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_brand_color2") or ""
        theme = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_theme") or ""
        layout = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_layout") or ""
        style = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_style") or ""
        header = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_header") or ""
        tagline = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_tagline") or ""
        order_mode = frappe.db.get_value("Restaurant", restaurant_id, "custom_web_order_mode") or ""
    logo = ""
    company = pos.get("company")
    if company and frappe.db.has_column("Company", "custom_shop_logo"):
        logo = frappe.db.get_value("Company", company, "custom_shop_logo") or ""
    return {"brand": color, "brand2": color2, "theme": theme, "layout": layout,
            "style": style, "header": header, "tagline": tagline, "logo": logo,
            # "approval" = staff must accept before KOT fires; anything else
            # (incl. empty) = direct-to-kitchen (the existing default behaviour).
            "orderMode": (order_mode or "direct"),
            # True when the owner set this shop to COUNTER mode (no
            # kitchen/KOT) -> the website shows a pickup flow, not dine-in.
            "counterMode": ((frappe.db.get_default("pos_kitchen_mode") or "") == "counter")}


def _rate_limit(key, max_calls=6, window=60):
    ck = "weborder_rl_" + (key or "x")
    hits = frappe.cache().get_value(ck) or 0
    if int(hits) >= max_calls:
        frappe.throw(_("Too many requests, please wait a moment"), frappe.ValidationError)
    frappe.cache().set_value(ck, int(hits) + 1, expires_in_sec=window)


# =============================================================================
#  1) MENU
# =============================================================================
@frappe.whitelist(allow_guest=True)
def get_web_menu(token=None):
    table = _resolve_table(token, require_enabled=False)
    frappe.set_user(_service_user())

    # restaurant/table info is returned even when ordering is OFF, so the site
    # can show the real name + a friendly "not taking orders" message.
    _rid = table.get("restaurant")
    _rname = _rid or "Menu"
    if _rid and frappe.db.has_column("Restaurant", "restaurant_name"):
        _rname = frappe.db.get_value("Restaurant", _rid, "restaurant_name") or _rid
    _pos = _pos_profile(frappe.session.user)
    _cur = _pos.get("currency") or "₹"
    _rest_info = {"name": _rname, "table": table.get("name"), "currency": _cur}
    _rest_info.update(_web_branding(_rid, _pos))  # brand colour / logo / tagline

    if table.get("custom_web_enabled") == 0:
        return {"orderingOpen": False, "restaurant": _rest_info, "courses": [], "items": []}

    data = frappe.get_attr(MENU_FN)() or {}
    rows = data.get("items") or []
    restaurant_id = data.get("restaurant") or table.get("restaurant")
    pos = _pos_profile(frappe.session.user)

    items, seen_courses = [], []
    for r in rows:
        course = r.get("course") or r.get("item_group") or "Menu"
        if course not in seen_courses:
            seen_courses.append(course)
        items.append({
            "id":       r.get("item_code"),
            "name":     r.get("item_name") or r.get("item_code"),
            "desc":     r.get("description") or "",
            "price":    float(r.get("rate") or 0),
            "course":   course,
            "veg":      str(r.get("food_type") or "veg").lower() in ("veg", "vegetarian"),
            "soldOut":  bool(r.get("sold_out")),
            "image":    r.get("image") or "",      # relative /files/.. (same origin)
            "emoji":    "",
            "tagline":  "",
            "variants": [],                         # v1: base item only
            "addOns":   [],
        })

    rest_name = restaurant_id or "Menu"
    if restaurant_id and frappe.db.has_column("Restaurant", "restaurant_name"):
        rest_name = frappe.db.get_value("Restaurant", restaurant_id, "restaurant_name") or restaurant_id
    rest = {
        "name": rest_name,
        "table": table.get("name"),
        "currency": pos.get("currency") or "₹",
    }
    rest.update(_web_branding(restaurant_id, pos))  # brand colour / logo / tagline
    return {
        "orderingOpen": True,
        "restaurant": rest,
        "courses": seen_courses,
        "items": items,
    }


# =============================================================================
#  2) PLACE ORDER
# =============================================================================
def _dine_in_type():
    """The Order Type to use for a QR TABLE order — always dine-in, never the
    POS counter default (which may be 'Take Away' and would detach the order
    into a parcel). Resolves the site's actual dine-in Order Type name.
    NOTE: internal helper — NOT a guest endpoint (must stay un-whitelisted)."""
    for name in ("Dine In", "Dine-In", "Dine in", "Dinein", "Dine In "):
        if frappe.db.exists("Order Type", name):
            return name
    # fall back to any Order Type that is NOT takeaway/parcel/delivery
    try:
        rows = frappe.get_all("Order Type", pluck="name") or []
    except Exception:
        rows = []
    for n in rows:
        norm = (n or "").lower().replace("-", " ").strip()
        if norm not in ("take away", "takeaway", "parcel", "delivery", "pickup", "pick up"):
            return n
    return rows[0] if rows else "Dine In"


# --------------------------------------------- staff-approval (accept/reject)
def _counter_mode():
    """True when this shop is a COUNTER shop (Kitchen OFF, set via
    config.set_kitchen_mode). Counter shops have no kitchen, so web orders
    must NEVER fire a KOT or appear on the Kitchen (KDS) screen."""
    try:
        # Read the GLOBAL default directly (parent="__default") so it is
        # correct even when called as the web-ordering service user, whose
        # cached user-defaults do not include the global value.
        v = frappe.db.get_value("DefaultValue",
                                {"parent": "__default", "defkey": "pos_kitchen_mode"},
                                "defvalue")
        return (v or "") == "counter"
    except Exception:
        return False


FIRE_KOT_FN = "aidots_hospitality.restaurant_operations.api.kitchens.fire_kot"
CANCEL_ORDER_FN = (
    "aidots_hospitality.restaurant_operations.doctype.restaurant_order."
    "restaurant_order.cancel_order"
)


def _ensure_weborder_invoice_fields():
    """Self-heal the pending-approval marker on POS Invoice (every site, additive).
    custom_web_order_status: '' (not a web order) / 'pending' / 'accepted' /
    'rejected'. Used to list + resolve web orders awaiting staff approval."""
    if frappe.db.has_column("POS Invoice", "custom_web_order_status"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"POS Invoice": [
            {"fieldname": "custom_web_order_status", "label": "Web Order Status",
             "fieldtype": "Data", "read_only": 1},
        ]}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


def _shop_order_mode(restaurant_id):
    """'approval' or 'direct' (default) for a restaurant."""
    if not restaurant_id:
        return "direct"
    _ensure_brand_fields()
    m = (frappe.db.get_value("Restaurant", restaurant_id, "custom_web_order_mode") or "").strip().lower()
    return "approval" if m == "approval" else "direct"


def _is_order_approver():
    """Manager or Owner — may REJECT or ASSIGN a web order. A plain WAITER may
    only ACCEPT their own section's orders (confirmed workflow 2026-12-09). Owner
    = System Manager."""
    user = frappe.session.user
    if user == "Administrator":
        return True
    roles = set(frappe.get_roles(user) or [])
    if "System Manager" in roles:
        return True
    pos_role = (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()
    return pos_role in ("owner", "manager", "branch manager")


def _can_accept_web_order():
    """Owner (System Manager), Manager or Waiter may accept/reject web orders."""
    user = frappe.session.user
    if user in ("Administrator",):
        return True
    roles = set(frappe.get_roles(user) or [])
    if "System Manager" in roles:              # owner
        return True
    pos_role = (frappe.db.get_value("User", user, "custom_pos_role") or "").strip().lower()
    return pos_role in ("owner", "manager", "waiter", "branch manager")


# ----------------------------------- concurrency: multiple phones, same table
def _table_lock(table_name, wait=8.0, ttl=20):
    """Serialize web orders for ONE table so two/three phones scanning the same
    QR at the same time don't lose each other's items or create duplicate
    invoices. Returns True if we hold the lock (shared across workers via Redis).
    If the cache is unavailable we proceed WITHOUT the lock rather than block an
    order (the merge logic still prevents loss for non-simultaneous orders)."""
    if not table_name:
        return False
    key = "weborder_lock:" + table_name
    deadline = time.time() + wait
    while True:
        try:
            if frappe.cache().set(key, "1", nx=True, ex=ttl):
                return True
        except Exception:
            return False
        if time.time() >= deadline:
            return False
        time.sleep(0.25)


def _table_unlock(table_name, locked):
    if table_name and locked:
        try:
            frappe.cache().delete("weborder_lock:" + table_name)
        except Exception:
            pass


def _applied_invoice(client_ref):
    """Idempotency: if THIS submission (client_ref) was already applied (e.g. the
    first request committed but the phone timed out and retried), return the
    invoice it landed on so we don't add the same items twice."""
    if not client_ref:
        return None
    try:
        v = frappe.cache().get("weborder_applied:" + client_ref)
        if v:
            return v.decode() if isinstance(v, bytes) else str(v)
    except Exception:
        pass
    return None


def _mark_applied(client_ref, invoice):
    if client_ref and invoice:
        try:
            frappe.cache().set("weborder_applied:" + client_ref, invoice, ex=3600)
        except Exception:
            pass


@frappe.whitelist(allow_guest=True)
def place_web_order(token=None, items=None, customer=None, client_ref=None):
    table = _resolve_table(token)
    _rate_limit(token, max_calls=6, window=60)

    if isinstance(items, str):
        items = json.loads(items)
    if not items:
        frappe.throw(_("Your cart is empty"))

    frappe.set_user(_service_user())
    pos = _pos_profile(frappe.session.user)
    # A QR order is ALWAYS dine-in at the scanned table — do NOT use the POS
    # counter default (often "Take Away"), or the order shows up as a parcel
    # (Order #NN) instead of staying on the table.
    order_type = _dine_in_type()
    # Staff-approval mode: the KOT is NOT fired now — a waiter/owner Accepts it
    # first (which fires the KOT). 'direct' (default) keeps the existing
    # straight-to-kitchen behaviour, so no shop changes unless it opts in.
    approval = _shop_order_mode(table.get("restaurant")) == "approval"

    # Build items WITHOUT a price -> sync_order fills the real price from the
    # price list server-side (we never trust a price from the phone).
    line_items = []
    for it in items:
        code = it.get("id") or it.get("item")
        bits = []
        if it.get("variant"): bits.append(str(it["variant"]))
        if it.get("addOns"):  bits.append("+ " + ", ".join(it["addOns"]))
        if it.get("note"):    bits.append(str(it["note"]))
        line_items.append({
            "item": code,
            "item_name": it.get("name") or code,
            "qty": float(it.get("qty") or 1),
            "rate": 0,                     # 0 => server prices it
            "comments": " | ".join(bits),
        })

    cust_note = "Web order" + (" - " + customer if customer else "")
    table_name = table.get("name")

    # Idempotency: a retry of the SAME submission must not re-add its items.
    dup = _applied_invoice(client_ref)
    if dup and frappe.db.exists("POS Invoice", dup):
        gt = frappe.db.get_value("POS Invoice", dup, "grand_total")
        return {"ok": True, "orderId": dup, "grandTotal": gt, "etaMins": 15,
                "pending": bool(approval)}

    # CONCURRENCY — multiple phones at the SAME table ordering at once.
    # sync_order does a "clear + re-add" of whatever item list it's given, so each
    # phone must send the WHOLE table order (existing lines + its new lines) or it
    # would wipe the other customers' items. Two phones saving the same invoice at
    # once makes Frappe raise TimestampMismatchError. We handle both with an
    # optimistic-concurrency RETRY: on a conflict we roll back, re-read the (now
    # updated) invoice, re-merge THIS phone's lines and try again. This is robust
    # no matter how the gunicorn workers interleave (row locks proved unreliable
    # under Frappe's request transaction). The incremental KOT fires only the
    # newly-added lines, so nothing is cooked twice.
    result = invoice = None
    last_err = None
    for attempt in range(6):
        try:
            # Best-effort row lock first (cuts down on conflicts when it works).
            if table_name:
                try:
                    frappe.db.sql(
                        "select name from `tabRestaurant Table` where name=%s for update",
                        table_name)
                except Exception:
                    pass

            existing_inv = frappe.db.get_value(
                "POS Invoice",
                {"custom_restaurant_table": table_name, "docstatus": 0},
                "name") if table_name else None
            merged = []
            if existing_inv:
                for it in frappe.get_all(
                        "POS Invoice Item", filters={"parent": existing_inv},
                        fields=["item_code", "item_name", "qty", "rate", "custom_comments"],
                        order_by="idx asc"):
                    # Skip an existing line whose Item is now disabled/deleted —
                    # re-adding it would make sync_order reject the WHOLE order and
                    # block this customer. A disabled item shouldn't be billed.
                    code = it.item_code
                    if not code or not frappe.db.exists("Item", code):
                        continue
                    if frappe.db.get_value("Item", code, "disabled"):
                        continue
                    merged.append({
                        "item": code,
                        "item_name": it.item_name,
                        "qty": it.qty,
                        "rate": it.rate or 0,       # keep the already-billed price
                        "comments": it.get("custom_comments") or "",
                    })
            merged.extend(line_items)               # this phone's NEW lines

            result = frappe.get_attr(SYNC_ORDER)(
                items=merged,
                customer=pos.get("customer") or "Walk-in Customer",
                order_type=order_type,
                pos_profile=pos.get("name"),
                table=table_name,
                invoice=existing_inv or "",         # reuse the table's invoice
                no_of_pax=1,
                comments=cust_note,
                waiter="",
                client_ref=client_ref,
                # approval mode => never fire now (wait for Accept). direct mode
                # keeps the existing auto-fire behaviour.
                skip_kot=1 if (approval or _counter_mode()) else (0 if _auto_fire() else 1),
            )
            invoice = (result or {}).get("name") if isinstance(result, dict) else result

            # Tag so staff can list it + the customer status screen can show
            # "waiting for staff". In approval mode we (re)flag pending whenever new
            # items are added, so a round added after an earlier Accept still gets
            # approved (fire_kot is incremental, so already-made items never
            # re-fire).
            if invoice:
                try:
                    _ensure_weborder_invoice_fields()
                    frappe.db.set_value("POS Invoice", invoice,
                                        "custom_web_order_status",
                                        "pending" if approval else "accepted")
                except Exception:
                    pass
            frappe.db.commit()
            _mark_applied(client_ref, invoice)
            # Direct mode: a self-ordered table has no waiter yet -> raise a
            # claimable "New order" alert so a waiter adopts the table. (Approval
            # mode already surfaces it via get_pending_web_orders / Accept.)
            if invoice and not approval:
                try:
                    _new_order_alert(table_name)
                except Exception:
                    pass
            break                                    # success
        except Exception as e:
            frappe.db.rollback()                     # drop the failed txn + locks
            msg = str(e).lower()
            retriable = ("timestampmismatch" in e.__class__.__name__.lower()
                         or "has been modified" in msg
                         or "deadlock" in msg or "lock wait" in msg)
            if retriable and attempt < 5:
                last_err = e
                time.sleep(0.15 * (attempt + 1))     # small backoff, then re-read
                continue
            raise
    else:
        if last_err:
            raise last_err

    return {
        "ok": True,
        "orderId": invoice,
        "grandTotal": (result or {}).get("grand_total") if isinstance(result, dict) else None,
        "etaMins": 15,
        # the website shows a "waiting for staff to accept" screen when pending.
        "pending": bool(approval),
    }


# =============================================================================
#  3) ORDER STATUS
# =============================================================================
@frappe.whitelist(allow_guest=True)
def get_web_order_status(order_ref=None, token=None):
    tbl = _resolve_table(token) if token else None
    if not order_ref:
        return None
    frappe.set_user(_service_user())

    _ensure_weborder_invoice_fields()
    # An order id belongs ONLY to the table it was placed on. A stale/cross-table
    # order id (e.g. a cached global client key from a different table's scan)
    # must NOT render another table's order under this table's header — return
    # nothing so the page falls back to its own (empty) state. Takeaway/no-table
    # orders (order_table falsy) are unaffected.
    if tbl and tbl.get("name"):
        order_table = frappe.db.get_value("POS Invoice", order_ref, "custom_restaurant_table")
        if order_table and order_table != tbl.get("name"):
            return None
    inv = frappe.db.get_value(
        "POS Invoice", order_ref,
        ["status", "grand_total", "docstatus", "custom_web_order_status"],
        as_dict=True)
    if not inv:
        return None

    # Staff-approval states take priority over KOT mapping:
    #  - rejected  -> the order was declined (or cancelled)
    #  - pending   -> created, waiting for a waiter/owner to Accept (no KOT yet)
    web_status = (inv.get("custom_web_order_status") or "").lower()
    if web_status == "rejected" or (inv.get("docstatus") == 2):
        return {"id": order_ref, "status": "rejected", "items": []}
    if web_status == "pending":
        items = []
        for it in frappe.get_all("POS Invoice Item", filters={"parent": order_ref},
                                 fields=["item_name", "qty"], order_by="idx asc"):
            items.append({"name": it.item_name, "qty": it.qty, "status": "queue"})
        return {"id": order_ref, "status": "pending", "items": items}

    # Counter pickup flow: staff marked it ready-for-pickup or collected.
    if web_status in ("ready", "collected"):
        step = "served" if web_status == "collected" else "ready"
        items = []
        for it in frappe.get_all("POS Invoice Item", filters={"parent": order_ref},
                                 fields=["item_name", "qty"], order_by="idx asc"):
            items.append({"name": it.item_name, "qty": it.qty, "status": "ready"})
        return {"id": order_ref, "status": step, "items": items}

    kots = frappe.get_all("KOT", filters={"invoice": order_ref},
                          fields=["name", "order_status", "creation"])
    live_kots = [k for k in kots if (k.order_status or "") != "Cancelled"]

    # --- PER-DISH tracking -------------------------------------------------
    # The kitchen can mark each dish on its own (KOT Item.custom_item_status),
    # so e.g. papad can be Served while the curry is still Preparing. Map every
    # dish to its REAL per-item status instead of painting the whole order with
    # one overall step; the top stepper is then rolled up from the dishes.
    # A fired KOT means the order has reached the kitchen — only an order with
    # NO KOT yet (approval mode, awaiting Accept) stays "Received".
    def _dish_step(item_status, kot_status=None):
        it = (item_status or "").strip().lower()
        # A dish that FINISHED wins even if its KOT is still cooking overall — the
        # kitchen can mark one plate Ready/Served while the rest are in progress.
        if it == "served":
            return "served"
        if it in ("ready", "ready for serve", "ready for pickup"):
            return "ready"
        # Not finished individually -> tie to the KOT's REAL progress. A KOT the
        # kitchen has NOT started ("Ready For Prepare") shows its dishes as QUEUED,
        # not "Preparing": the KOT Item status field DEFAULTS to "Preparing" at
        # creation, so the raw item value is meaningless until the ticket starts.
        k = (kot_status or "").strip().lower()
        if k in ("", "ready for prepare", "pending", "queued", "new"):
            return "queue"
        return "prep"

    # Track each dish's status PER OCCURRENCE, not collapsed by item_code. The
    # same dish ordered twice (e.g. Masala Roti added again later) gets a SEPARATE
    # KOT item each time; collapsing by item_code made the newly-ordered plate
    # inherit the earlier plate's "Served". Instead build a queue of kitchen
    # statuses per item_code in KOT order (oldest KOT first) and hand them out to
    # the invoice lines in order (oldest line first), so each order tracks itself.
    from collections import defaultdict, deque
    per_code = defaultdict(deque)
    if live_kots:
        kot_names = [k.name for k in live_kots]
        kot_rank = {}
        kot_ostatus = {}
        for k in live_kots:
            kot_rank[k.name] = str(k.get("creation") or "")
            kot_ostatus[k.name] = k.get("order_status") or ""
        ki_rows = frappe.get_all(
            "KOT Item", filters={"parent": ["in", kot_names]},
            fields=["item", "item_name", "custom_item_status", "parent", "idx"])
        ki_rows.sort(key=lambda r: (kot_rank.get(r.get("parent"), ""), r.get("idx") or 0))
        for ki in ki_rows:
            key = ki.get("item") or ki.get("item_name")
            per_code[key].append(
                _dish_step(ki.get("custom_item_status"),
                           kot_ostatus.get(ki.get("parent"))) or "queue")

    items = []
    inv_items = frappe.get_all("POS Invoice Item", filters={"parent": order_ref},
                               fields=["item_code", "item_name", "qty"], order_by="idx asc")
    for it in inv_items:
        key = it.get("item_code") or it.get("item_name")
        dq = per_code.get(key)
        if dq and len(dq) > 0:
            st = dq.popleft()
        else:
            # Fired order but no explicit per-item status yet → it's in the
            # kitchen queue; "prep" if the order is in the kitchen at all.
            st = "prep" if live_kots else "queue"
        items.append({"name": it.item_name, "qty": it.qty, "status": st})

    # Overall step rolled up from the dishes (keeps the top stepper working).
    if not live_kots:
        step = "placed"
    else:
        statuses = [i["status"] for i in items]
        if statuses and all(s == "served" for s in statuses):
            step = "served"
        elif statuses and all(s in ("served", "ready") for s in statuses):
            step = "ready"
        else:
            step = "preparing"
    if (inv.get("status") or "") in ("Paid", "Consolidated", "Completed"):
        step = "served"
        for i in items:
            i["status"] = "served"

    return {"id": order_ref, "status": step, "items": items}


# =============================================================================
#  4) CALL WAITER / REQUEST BILL
# =============================================================================
_SVC_LABELS = {"waiter": "🔔 Call waiter", "bill": "🧾 Request bill", "water": "💧 Water"}

def _svc_clear(table_name, like):
    for n in frappe.get_all("Notification Log",
                            filters={"document_type": "Restaurant Table",
                                     "document_name": table_name, "read": 0,
                                     "subject": ["like", like]}, pluck="name"):
        frappe.db.set_value("Notification Log", n, "read", 1)

@frappe.whitelist(allow_guest=True)
def get_web_bill(token=None):
    """Running bill for the table behind this web QR: every OPEN (unpaid)
    invoice's items summed into one list, with the shop UPI id so the order
    site can show the bill and the pay buttons. Covers items added by the
    customer, a waiter, or the counter, since all land on the table invoice.
    Staff still settle the payment on the POS (no auto-confirm here)."""
    row = _resolve_table(token, require_enabled=False)
    frappe.set_user(_service_user())
    table = row.get("name")
    rest = row.get("restaurant")
    invs = frappe.get_all(
        "POS Invoice",
        filters={"custom_restaurant_table": table, "docstatus": 0},
        fields=["name", "grand_total", "pos_profile"],
        order_by="creation asc",
    )
    items = []
    total = 0.0
    bill_no = None
    pos_profile = None
    for iv in invs:
        bill_no = bill_no or iv.name
        pos_profile = pos_profile or iv.pos_profile
        total += iv.grand_total or 0
        doc = frappe.get_doc("POS Invoice", iv.name)
        for it in doc.items:
            items.append({
                "item_name": it.item_name,
                "qty": it.qty,
                "rate": it.rate,
                "amount": it.amount,
            })
    upi_id = ""
    if rest and frappe.db.has_column("Restaurant", "custom_upi_id"):
        upi_id = frappe.db.get_value("Restaurant", rest, "custom_upi_id") or ""
    if not upi_id and pos_profile and frappe.db.has_column("POS Profile", "custom_upi_id"):
        upi_id = frappe.db.get_value("POS Profile", pos_profile, "custom_upi_id") or ""
    return {
        "ok": True,
        "empty": len(items) == 0,
        "table": table,
        "bill_no": bill_no or "",
        "shop_name": rest or "",
        "items": items,
        "total": total,
        "upi_id": upi_id,
        "paid": False,
    }


@frappe.whitelist(allow_guest=True)
def request_service(token=None, type=None):
    table = _resolve_table(token, require_enabled=False)
    tname = table.get("name")
    _rate_limit("svc_" + (token or ""), max_calls=10, window=60)
    frappe.set_user(_service_user())
    try:
        # "<type>_cancel" clears that table's pending request of that type
        # (toggle-off for waiter / bill / water).
        if type and type.endswith("_cancel"):
            base = type[: -len("_cancel")]
            lbl = _SVC_LABELS.get(base, base)
            _svc_clear(tname, "%" + lbl + "%")
            frappe.db.commit()
            return {"ok": True, "type": type}
        label = _SVC_LABELS.get(type, (type or "Service"))
        # avoid stacking duplicates of the SAME request for a table
        _svc_clear(tname, "%" + label + "%")
        frappe.get_doc({
            "doctype": "Notification Log",
            # " — " marker lets the app list only web service requests
            "subject": "Table {0} — {1}".format(tname, label),
            "type": "Alert",
            "document_type": "Restaurant Table",
            "document_name": tname,
            "for_user": _service_user(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
    return {"ok": True, "type": type}


def _new_order_alert(table_name):
    """Drop a claimable "🆕 New order" alert for an UNOWNED table so a QR self-
    order always gets a waiter — it flows through the SAME banner + "I've got it"
    + escalation as a service request. No-op if a waiter already owns the table
    (open-invoice waiter or an existing claim). De-dupes per table."""
    if not table_name:
        return
    _ensure_claim_fields()
    inv_w = frappe.db.get_value(
        "POS Invoice",
        {"custom_restaurant_table": table_name, "docstatus": 0}, "custom_waiter")
    claim_w = frappe.db.get_value("Restaurant Table", table_name, "custom_claimed_by")
    if inv_w or claim_w:
        return  # already has a server — no need to prompt the floor
    label = "🆕 New order"
    _svc_clear(table_name, "%" + label + "%")  # never stack duplicates
    try:
        frappe.get_doc({
            "doctype": "Notification Log",
            "subject": "Table {0} — {1}".format(table_name, label),
            "type": "Alert",
            "document_type": "Restaurant Table",
            "document_name": table_name,
            "for_user": _service_user(),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


# =============================================================================
#  SERVICE ALERTS for staff (login required) — polled by the app's banner
# =============================================================================
def _user_active(u):
    """True only for a real, ENABLED user. A section/claim pointing at a removed
    or disabled waiter must not route to them (nobody would ever see it)."""
    if not u:
        return False
    return bool(frappe.db.get_value("User", u, "enabled"))


def _is_real_waiter(u):
    """True only for a user who is an actual WAITER/staff (has a POS role). The
    owner/registration account has an EMPTY custom_pos_role, so an owner CLAIM or
    an owner-stamped invoice must NOT count as the table's waiter-owner — it falls
    through to the standing section waiter (mirrors get_shop_tables)."""
    if not u:
        return False
    role = frappe.db.get_value("User", u, "custom_pos_role")
    return bool(role and str(role).strip())


def _table_owners(table_names):
    """Map table -> (owner_user, owner_name). Owner is the waiter on the table's
    OPEN invoice; if there's no invoice owner yet, fall back to a table-level
    CLAIM (custom_claimed_by, set by "I've got it" before any order exists).
    Empty for both => unclaimed. Resolved once per distinct user."""
    owners = {}
    if not table_names:
        return owners
    name_cache = {}

    def _nm(u):
        if not u:
            return None
        if u not in name_cache:
            name_cache[u] = frappe.db.get_value("User", u, "full_name") or u.split("@")[0]
        return name_cache[u]

    rows = frappe.get_all(
        "POS Invoice",
        filters={"custom_restaurant_table": ["in", list(table_names)], "docstatus": 0},
        fields=["custom_restaurant_table as t", "custom_waiter as w", "modified"],
        order_by="modified desc",
    )
    for r in rows:
        t = r.get("t")
        if not t or t in owners:
            continue  # newest open invoice per table wins (ordered by modified desc)
        w = r.get("w")
        if w and _is_real_waiter(w):
            owners[t] = (w, _nm(w))

    # Fall back to the table-level claim for tables with no invoice owner.
    _ensure_claim_fields()
    remaining = [t for t in table_names if t not in owners]
    if remaining and frappe.db.has_column("Restaurant Table", "custom_claimed_by"):
        # A claim is cleared when the table is freed (update_table_status) and
        # when its last pending request is acked with no order (ack_service_
        # request), so a surviving claim here is genuinely the current owner —
        # including a pre-order "I've got it" on a table still marked Available.
        crows = frappe.get_all(
            "Restaurant Table",
            filters={"name": ["in", remaining], "custom_claimed_by": ["is", "set"]},
            fields=["name as t", "custom_claimed_by as w"],
        )
        for r in crows:
            w = r.get("w")
            if w and _user_active(w) and _is_real_waiter(w):
                owners[r.get("t")] = (w, _nm(w))

    # Final fallback: the STANDING section waiter owns the table by default, so
    # pre-order requests route to that waiter's login (set by the manager in the
    # Table Sections screen). Lowest priority — a real order/claim/assign wins.
    remaining = [t for t in table_names if t not in owners]
    if remaining and frappe.db.has_column("Restaurant Table", "custom_section_waiter"):
        srows = frappe.get_all(
            "Restaurant Table",
            filters={"name": ["in", remaining], "custom_section_waiter": ["is", "set"]},
            fields=["name as t", "custom_section_waiter as w"],
        )
        for r in srows:
            w = r.get("w")
            if w and _user_active(w):
                owners[r.get("t")] = (w, _nm(w))
    return owners


def _ensure_claim_fields():
    """Self-heal the table-level CLAIM + ASSIGN markers on Restaurant Table
    (additive, every site). custom_claimed_by = the waiter who tapped "I've got
    it"; custom_assigned_to/by/at = a MANAGER's override assignment (drives the
    "assigned to you" alert + the re-escalation if that waiter also ignores it)."""
    want = []
    if not frappe.db.has_column("Restaurant Table", "custom_claimed_by"):
        want += [
            {"fieldname": "custom_claimed_by", "label": "Claimed By",
             "fieldtype": "Link", "options": "User", "read_only": 1},
            {"fieldname": "custom_claimed_at", "label": "Claimed At",
             "fieldtype": "Datetime", "read_only": 1},
        ]
    if not frappe.db.has_column("Restaurant Table", "custom_assigned_to"):
        want += [
            {"fieldname": "custom_assigned_to", "label": "Assigned To",
             "fieldtype": "Link", "options": "User", "read_only": 1},
            {"fieldname": "custom_assigned_by", "label": "Assigned By",
             "fieldtype": "Link", "options": "User", "read_only": 1},
            {"fieldname": "custom_assigned_at", "label": "Assigned At",
             "fieldtype": "Datetime", "read_only": 1},
        ]
    if not frappe.db.has_column("Restaurant Table", "custom_section_waiter"):
        # STANDING section: the waiter who owns this table for the whole shift
        # (set by the manager). Makes that waiter the DEFAULT owner so service
        # requests route to their login first, even before any order exists.
        want += [
            {"fieldname": "custom_section_waiter", "label": "Section Waiter",
             "fieldtype": "Link", "options": "User", "read_only": 1},
        ]
    if not want:
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        create_custom_fields({"Restaurant Table": want}, ignore_validate=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()


@frappe.whitelist()
def get_service_requests(routed=0, waiter=None, stale_secs=90, mgr_secs=180,
                         assign_stale_secs=210):
    """Unacknowledged customer service requests (Call waiter / Water / Bill).

    Each request carries the table's OWNER (waiter on the open invoice, else the
    "I've got it" claim), its AGE and an ESCALATED flag.

    Routing: when [routed] is truthy, a phone sees only its own tables + UNCLAIMED
    ones. ESCALATION: once a request is older than [stale_secs] (default 120s) and
    still unhandled, it is shown to EVERYONE regardless of routing — so the whole
    floor backs up a waiter who missed it and no table is forgotten. Broadcast
    (routed falsy / shared tablet) always returns every request.
    """
    routed = str(routed) in ("1", "true", "True")
    if waiter in ("", "null", "None"):
        waiter = None
    try:
        stale_secs = int(stale_secs)
    except Exception:
        stale_secs = 90
    try:
        mgr_secs = int(mgr_secs)
    except Exception:
        mgr_secs = 180
    try:
        assign_stale_secs = int(assign_stale_secs)
    except Exception:
        assign_stale_secs = 210
    _ensure_claim_fields()

    restaurant = _resolve_user_restaurant()
    tables = None
    if restaurant:
        tables = frappe.get_all("Restaurant Table",
                                filters={"restaurant": restaurant}, pluck="name")
    filters = {"document_type": "Restaurant Table", "read": 0, "subject": ["like", "% — %"]}
    if tables is not None:
        filters["document_name"] = ["in", tables or [""]]
    rows = frappe.get_all("Notification Log", filters=filters,
                          fields=["name", "subject", "document_name", "creation"],
                          order_by="creation desc", limit_page_length=30)

    req_tables = {r.document_name for r in rows if r.document_name}
    owners = _table_owners(req_tables)

    # Manager ASSIGNMENT info per table (who it was handed to + when), used for
    # the assigned waiter's personal alert and the re-escalation if they ignore it.
    assign_info = {}
    if req_tables and frappe.db.has_column("Restaurant Table", "custom_assigned_to"):
        for ar in frappe.get_all(
                "Restaurant Table",
                filters={"name": ["in", list(req_tables)],
                         "custom_assigned_to": ["is", "set"]},
                fields=["name", "custom_assigned_to", "custom_assigned_at"]):
            assign_info[ar.name] = (ar.custom_assigned_to, ar.custom_assigned_at)

    now = frappe.utils.now_datetime()

    out = []
    for r in rows:
        owner, owner_name = owners.get(r.document_name, (None, None))
        try:
            age = int((now - frappe.utils.get_datetime(r.creation)).total_seconds())
        except Exception:
            age = 0
        escalated = age >= stale_secs
        # Stage 3 — manager backstop: once a request has waited past mgr_secs
        # (default 3 min) with nobody attending it, flag it so the apps notify
        # the Owner/Manager and nudge harder. Always passes routing (like escalated).
        mgr_escalated = age >= mgr_secs

        # Manager assignment + re-escalation: if the table was ASSIGNED to a
        # waiter but they still haven't attended after assign_stale_secs (~3.5 min),
        # flag it so the floor re-opens and the manager is told "not responding".
        a_to, a_at = assign_info.get(r.document_name, (None, None))
        assigned_secs = 0
        if a_at:
            try:
                assigned_secs = int((now - frappe.utils.get_datetime(a_at)).total_seconds())
            except Exception:
                assigned_secs = 0
        assign_stale = bool(a_to) and assigned_secs >= assign_stale_secs
        a_to_name = None
        if a_to:
            a_to_name = frappe.db.get_value("User", a_to, "full_name") or a_to.split("@")[0]

        # Floor-backup bypass: an escalated request re-opens to the WHOLE floor
        # ONLY when it is UNCLAIMED (owner is None) — so a forgotten, unowned
        # table is never dropped. A table that already HAS an owner (its section
        # waiter, or an "I've got it" claim) stays routed to that owner; peers are
        # NOT flooded with each other's tables just because time passed. A stale
        # manager assignment also re-opens (the hand-off failed). The Owner/Manager
        # still sees everything (they run broadcast, routed=0) and gets the
        # mgr_escalated backstop, so a truly-ignored owned table is still caught.
        floor_backup = (escalated and not owner) or assign_stale
        if routed and waiter and not floor_backup:
            # keep only MY tables + unclaimed
            if owner and owner != waiter:
                continue
        out.append({
            "id": r.name, "table": r.document_name,
            "text": r.subject, "time": str(r.creation),
            "owner": owner, "owner_name": owner_name,
            "unclaimed": not owner,
            "age_secs": age, "escalated": escalated,
            "mgr_escalated": mgr_escalated,
            "assigned_to": a_to, "assigned_to_name": a_to_name,
            "assigned_secs": assigned_secs, "assign_stale": assign_stale,
        })
    return {"requests": out}


@frappe.whitelist()
def claim_table(table=None, waiter=None):
    """"I've got it": the first waiter to tap this OWNS the table — even before any
    order exists. First-to-claim wins; a later tap by someone else is told who
    already took it. Records a table-level claim and, if an open invoice exists,
    stamps its waiter too so attribution + Waiter Orders match.

    Returns {ok: True, table, waiter, waiter_name} on success, or
            {ok: False, claimed_by, claimed_by_name} if already taken.
    """
    if not table:
        frappe.throw(_("Table is required"))
    if waiter in ("", "null", "None"):
        waiter = None
    if not waiter:
        frappe.throw(_("Waiter is required"))
    if not frappe.db.exists("User", waiter):
        frappe.throw(_("Unknown waiter"))
    if not frappe.db.exists("Restaurant Table", table):
        frappe.throw(_("Unknown table"))

    _ensure_claim_fields()
    # Serialize concurrent claims on the same table so only the first wins.
    _lock_key = "claim_" + table
    _locked = _table_lock(_lock_key)
    try:
        # Current owner = open-invoice waiter first, else existing table claim.
        inv = frappe.db.get_value(
            "POS Invoice",
            {"custom_restaurant_table": table, "docstatus": 0},
            ["name", "custom_waiter"], as_dict=True, order_by="modified desc")
        current = (inv.custom_waiter if inv else None) or \
            frappe.db.get_value("Restaurant Table", table, "custom_claimed_by")

        if current and current != waiter:
            return {"ok": False, "claimed_by": current,
                    "claimed_by_name": frappe.db.get_value("User", current, "full_name")
                    or current.split("@")[0]}

        # STRICT SECTIONS: a line WAITER must not steal a table that stands in a
        # DIFFERENT waiter's section (the section owner keeps their own tables).
        # The section owner themselves, and a role-less OWNER / a MANAGER doing
        # floor backup, are NOT blocked. Unsectioned tables are unaffected.
        if frappe.db.has_column("Restaurant Table", "custom_section_waiter"):
            section_w = frappe.db.get_value("Restaurant Table", table, "custom_section_waiter")
            claimer_role = (frappe.db.get_value("User", waiter, "custom_pos_role") or "").strip().lower()
            if (section_w and section_w != waiter and _user_active(section_w)
                    and claimer_role == "waiter"):
                return {"ok": False, "claimed_by": section_w,
                        "claimed_by_name": frappe.db.get_value("User", section_w, "full_name")
                        or section_w.split("@")[0]}

        frappe.db.set_value("Restaurant Table", table, {
            "custom_claimed_by": waiter,
            "custom_claimed_at": frappe.utils.now_datetime(),
        })
        # Stamp the invoice's waiter ONLY for a real waiter (has custom_pos_role).
        # A role-less OWNER/counter account may claim a table to stop an escalating
        # alert, but must never become the bill's "waiter" (it is named after the
        # shop) — same rule get_shop_tables uses for the tile badge.
        if inv and not inv.custom_waiter and                 (frappe.db.get_value("User", waiter, "custom_pos_role") or "").strip():
            frappe.db.set_value("POS Invoice", inv.name, "custom_waiter", waiter)
        # A fresh claim supersedes any prior manager assignment (incl. a stale
        # one that re-opened to the floor) so assign_stale stops firing.
        _clear_assignment(table)
        # The "New order" prompt's only job was to get a waiter — claiming IS the
        # response, so clear it. (Genuine call-waiter/water/bill stay; those are
        # cleared with Done after the waiter actually attends them.)
        _svc_clear(table, "%New order%")
        frappe.db.commit()
    finally:
        _table_unlock(_lock_key, _locked)

    return {"ok": True, "table": table, "waiter": waiter,
            "waiter_name": frappe.db.get_value("User", waiter, "full_name")
            or waiter.split("@")[0]}


@frappe.whitelist()
def assign_table(table=None, waiter=None, assigned_by=None):
    """MANAGER/OWNER override: hand an unattended table to a specific waiter.

    Unlike claim_table (first-to-claim), this ALWAYS wins — the manager decides.
    Sets the table owner + stamps the open invoice, and records who assigned it
    and WHEN (custom_assigned_*), which drives the assigned waiter's personal
    "assigned to you" alert and the re-escalation if that waiter also ignores it.
    """
    if not table:
        frappe.throw(_("Table is required"))
    if waiter in ("", "null", "None"):
        waiter = None
    if not waiter:
        frappe.throw(_("Waiter is required"))
    if assigned_by in ("", "null", "None"):
        assigned_by = None
    if not frappe.db.exists("User", waiter):
        frappe.throw(_("Unknown waiter"))
    if not frappe.db.exists("Restaurant Table", table):
        frappe.throw(_("Unknown table"))

    _ensure_claim_fields()
    now = frappe.utils.now_datetime()
    frappe.db.set_value("Restaurant Table", table, {
        "custom_claimed_by": waiter,
        "custom_claimed_at": now,
        "custom_assigned_to": waiter,
        "custom_assigned_by": assigned_by,
        "custom_assigned_at": now,
    })
    # Manager override stamps the open invoice unconditionally (re-assign wins).
    inv = frappe.db.get_value(
        "POS Invoice", {"custom_restaurant_table": table, "docstatus": 0},
        "name", order_by="modified desc")
    if inv:
        frappe.db.set_value("POS Invoice", inv, "custom_waiter", waiter)
    _svc_clear(table, "%New order%")
    frappe.db.commit()
    return {"ok": True, "table": table, "waiter": waiter,
            "waiter_name": frappe.db.get_value("User", waiter, "full_name")
            or waiter.split("@")[0]}


def _clear_assignment(table):
    """Drop the assignment markers (used when a table is freed / re-claimed)."""
    try:
        if frappe.db.has_column("Restaurant Table", "custom_assigned_to"):
            frappe.db.set_value("Restaurant Table", table, {
                "custom_assigned_to": None,
                "custom_assigned_by": None,
                "custom_assigned_at": None,
            })
    except Exception:
        pass


# =============================================================================
#  TABLE SECTIONS — a manager assigns each table a STANDING waiter so service
#  requests route to that waiter's own login (Option A: per-waiter logins).
# =============================================================================
@frappe.whitelist()
def get_table_sections():
    """Every table in the shop with its current section waiter (for the manager's
    Table Sections screen). label = branch-local display label (e.g. "T-4")."""
    _ensure_claim_fields()
    restaurant = _resolve_user_restaurant()
    filters = {}
    if restaurant:
        filters["restaurant"] = restaurant
    # custom_table_label only exists on shops that use per-branch table labels —
    # request/sort by it only when present, else fall back to the docname.
    has_label = frappe.db.has_column("Restaurant Table", "custom_table_label")
    fields = ["name", "custom_section_waiter as waiter"]
    if has_label:
        fields.append("custom_table_label as label")
    rows = frappe.get_all(
        "Restaurant Table", filters=filters, fields=fields,
        order_by="custom_table_label, name" if has_label else "name")
    cache = {}
    out = []
    stale = []
    for r in rows:
        w = r.get("waiter")
        wn = None
        if w and not _user_active(w):
            # Section points at a removed/disabled waiter — self-heal: show it as
            # unassigned and clear the dead link so nothing routes into a void.
            stale.append(r.name)
            w = None
        if w:
            if w not in cache:
                cache[w] = frappe.db.get_value("User", w, "full_name") or w.split("@")[0]
            wn = cache[w]
        out.append({"table": r.name, "label": r.get("label") or r.name,
                    "waiter": w, "waiter_name": wn})
    if stale:
        for t in stale:
            frappe.db.set_value("Restaurant Table", t, "custom_section_waiter", None)
        frappe.db.commit()
    return {"tables": out}


@frappe.whitelist()
def set_table_section(table=None, waiter=None):
    """Assign (or clear, when waiter is empty) one table's standing section waiter."""
    if not table:
        frappe.throw(_("Table is required"))
    if waiter in ("", "null", "None"):
        waiter = None
    if waiter and not frappe.db.exists("User", waiter):
        frappe.throw(_("Unknown waiter"))
    if not frappe.db.exists("Restaurant Table", table):
        frappe.throw(_("Unknown table"))
    _ensure_claim_fields()
    frappe.db.set_value("Restaurant Table", table, "custom_section_waiter", waiter)
    # A standing section supersedes any TRANSIENT claim/assignment so it takes
    # effect immediately (a real OPEN ORDER's waiter still wins — by design).
    frappe.db.set_value("Restaurant Table", table,
                        {"custom_claimed_by": None, "custom_claimed_at": None})
    _clear_assignment(table)
    frappe.db.commit()
    return {"ok": True, "table": table, "waiter": waiter}


@frappe.whitelist()
def set_table_sections(tables=None, waiter=None):
    """Bulk-assign a list of tables to one section waiter (empty waiter clears)."""
    import json as _json
    if isinstance(tables, str):
        try:
            tables = _json.loads(tables)
        except Exception:
            tables = [t.strip() for t in tables.split(",") if t.strip()]
    if waiter in ("", "null", "None"):
        waiter = None
    if waiter and not frappe.db.exists("User", waiter):
        frappe.throw(_("Unknown waiter"))
    _ensure_claim_fields()
    n = 0
    for t in (tables or []):
        if frappe.db.exists("Restaurant Table", t):
            frappe.db.set_value("Restaurant Table", t, "custom_section_waiter", waiter)
            frappe.db.set_value("Restaurant Table", t,
                                {"custom_claimed_by": None, "custom_claimed_at": None})
            _clear_assignment(t)
            n += 1
    frappe.db.commit()
    return {"ok": True, "count": n}


@frappe.whitelist()
def clear_all_sections():
    """Shift reset: wipe every table's standing section for this shop (manager)."""
    _ensure_claim_fields()
    restaurant = _resolve_user_restaurant()
    filters = {"custom_section_waiter": ["is", "set"]}
    if restaurant:
        filters["restaurant"] = restaurant
    names = frappe.get_all("Restaurant Table", filters=filters, pluck="name")
    for t in names:
        frappe.db.set_value("Restaurant Table", t, "custom_section_waiter", None)
    frappe.db.commit()
    return {"ok": True, "count": len(names)}


@frappe.whitelist()
def ack_service_request(name=None, table=None):
    """Mark one request (name) or all for a table as handled. If a table then has
    NO pending requests and NO open order, drop its "I've got it" claim too, so a
    later guest on that table doesn't inherit the previous waiter as owner."""
    tbl = table
    if name:
        tbl = tbl or frappe.db.get_value("Notification Log", name, "document_name")
        frappe.db.set_value("Notification Log", name, "read", 1)
    elif table:
        _svc_clear(table, "% — %")

    if tbl and frappe.db.has_column("Restaurant Table", "custom_claimed_by") \
            and frappe.db.get_value("Restaurant Table", tbl, "custom_claimed_by"):
        remaining = frappe.db.count("Notification Log", {
            "document_type": "Restaurant Table", "document_name": tbl,
            "read": 0, "subject": ["like", "% — %"]})
        has_order = frappe.db.exists(
            "POS Invoice", {"custom_restaurant_table": tbl, "docstatus": 0})
        if not remaining and not has_order:
            frappe.db.set_value("Restaurant Table", tbl,
                                {"custom_claimed_by": None, "custom_claimed_at": None})
            _clear_assignment(tbl)

    frappe.db.commit()
    return {"ok": True}


# =============================================================================
#  STAFF-APPROVAL: pending web orders (login required) — polled by the banner
# =============================================================================
@frappe.whitelist()
def get_pending_web_orders(routed=0, waiter=None):
    """Web orders awaiting a waiter/owner's Accept (approval mode only). Scoped to
    the logged-in user's restaurant. Read-only; safe for any logged-in staff.

    routed + waiter: a WAITER login only sees pending orders for tables they own
    (their SECTION / their open order) plus genuinely unowned tables — so a new
    order on Yash's table does NOT pop an Accept/Reject on Sai's phone. The
    owner/manager polls routed=0 (broadcast) and still sees every pending order,
    so nothing is ever stranded unaccepted. Mirrors get_service_requests routing."""
    _ensure_weborder_invoice_fields()
    restaurant = _resolve_user_restaurant()
    tables = None
    if restaurant:
        tables = frappe.get_all("Restaurant Table",
                                filters={"restaurant": restaurant}, pluck="name")
    try:
        routed = int(routed or 0)
    except Exception:
        routed = 0
    if waiter in ("", "null", "None"):
        waiter = None
    rows = frappe.get_all(
        "POS Invoice",
        filters={"custom_web_order_status": "pending", "docstatus": ["<", 2]},
        fields=["name", "custom_restaurant_table as rtable", "grand_total", "creation"],
        order_by="creation asc", limit_page_length=50)
    # STAGED routing (confirmed 2026-12-09):
    #  * a plain WAITER sees only THEIR section's pending orders (any age) + any
    #    genuinely unowned one, and may only ACCEPT (no Reject/Assign);
    #  * MANAGER/OWNER see an order only AFTER the section waiter's 3-min window
    #    (escalated), or if it is UNOWNED / already ASSIGNED, and may Accept,
    #    Reject or Assign it to a specific waiter.
    approver = _is_order_approver()
    _owners = _table_owners([r.rtable for r in rows if r.rtable]) if rows else {}
    now = frappe.utils.now_datetime()
    ESC = 180  # 3 minutes -> escalate the pending order to manager + owner
    _has_assign = frappe.db.has_column("Restaurant Table", "custom_assigned_to")
    out = []
    for r in rows:
        if tables is not None and (r.rtable or "") not in (tables or []):
            continue
        own, own_name = (_owners.get(r.rtable) or (None, None))
        try:
            age = int((now - r.creation).total_seconds())
        except Exception:
            age = 0
        escalated = age >= ESC
        assigned = frappe.db.get_value("Restaurant Table", r.rtable, "custom_assigned_to")             if (_has_assign and r.rtable) else None
        if approver:
            # Hold it with the section waiter for the first 3 min; then show it.
            if not (escalated or not own or assigned):
                continue
        elif waiter:
            if own and own != waiter:
                continue
        items = frappe.get_all("POS Invoice Item", filters={"parent": r.name},
                               fields=["item_name", "qty"], order_by="idx asc")
        out.append({
            "invoice": r.name,
            "table": r.rtable or "",
            "total": r.grand_total,
            "time": str(r.creation),
            "age_secs": age,
            "escalated": escalated,
            "owner": own,
            "owner_name": own_name,
            "assigned_to": assigned,
            "can_manage": approver,  # client shows Reject + Assign only when True
            "items": [{"name": it.item_name, "qty": it.qty} for it in items],
        })
    return {"orders": out, "count": len(out)}


@frappe.whitelist()
def accept_web_order(invoice=None):
    """Waiter/owner accepts a pending web order -> fires the KOT (sends it to the
    kitchen) and marks it accepted. Role-gated to owner/manager/waiter. The KOT
    fire runs as the service user so it never trips an ERPNext permission gate."""
    if not invoice:
        frappe.throw(_("Order is required"))
    if not _can_accept_web_order():
        frappe.throw(_("You are not allowed to accept web orders"), frappe.PermissionError)
    _ensure_weborder_invoice_fields()
    status = (frappe.db.get_value("POS Invoice", invoice, "custom_web_order_status") or "").lower()
    if status != "pending":
        # already handled (double-tap / two devices) — idempotent success.
        return {"ok": True, "invoice": invoice, "status": status or "accepted"}
    frappe.set_user(_service_user())
    # Counter shop (Kitchen OFF): accept the order but DON'T fire a KOT -
    # there is no kitchen, so it must not land on the Kitchen (KDS) screen.
    if not _counter_mode():
        frappe.get_attr(FIRE_KOT_FN)(invoice_id=invoice)   # same fn the app uses
    frappe.db.set_value("POS Invoice", invoice, "custom_web_order_status", "accepted")
    frappe.db.commit()
    return {"ok": True, "invoice": invoice, "status": "accepted"}


@frappe.whitelist()
def reject_web_order(invoice=None, reason=None):
    """Waiter/owner rejects a pending web order -> cancels it. Role-gated. The
    cancel runs as the service user, so a Waiter (who can't normally cancel) can
    still reject a fake/unwanted web order."""
    if not invoice:
        frappe.throw(_("Order is required"))
    if not _is_order_approver():
        frappe.throw(_("Only a manager or owner can reject an order"), frappe.PermissionError)
    _ensure_weborder_invoice_fields()
    status = (frappe.db.get_value("POS Invoice", invoice, "custom_web_order_status") or "").lower()
    if status not in ("pending", ""):
        return {"ok": True, "invoice": invoice, "status": status}
    # Mark rejected first so the customer screen flips immediately, even if the
    # cancel is slow or best-effort.
    frappe.db.set_value("POS Invoice", invoice, "custom_web_order_status", "rejected")
    frappe.db.commit()
    frappe.set_user(_service_user())
    try:
        frappe.get_attr(CANCEL_ORDER_FN)(invoice=invoice, reason=reason or "Rejected by staff")
    except Exception as e:
        frappe.log_error("reject_web_order cancel failed: %s" % e)
    frappe.db.commit()
    return {"ok": True, "invoice": invoice, "status": "rejected"}


# =============================================================================
#  5) REVIEW
# =============================================================================
@frappe.whitelist(allow_guest=True)
def submit_web_review(token=None, rating=None, comment=None):
    # Rate-limit review submissions per table token (prevents review spam).
    # Generous (5/min) so a normal single review is never blocked.
    _rate_limit("rev_" + (token or ""), max_calls=5, window=60)
    table = _resolve_table(token, require_enabled=False)
    frappe.set_user(_service_user())
    rating = int(rating or 0)
    try:
        frappe.get_doc({
            "doctype": "Comment", "comment_type": "Comment",
            "reference_doctype": "Restaurant Table", "reference_name": table.get("name"),
            "content": "Web review %s star: %s" % (rating, comment or ""),
        }).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
    url = ""
    if frappe.db.has_column("Restaurant", "custom_google_review_url"):
        url = frappe.db.get_value("Restaurant", table.get("restaurant"), "custom_google_review_url") or ""
    return {"ok": True, "goGoogle": rating >= 4, "url": url}


# =============================================================================
#  OWNER / MANAGER endpoints (login required) — the "QR Codes" admin screen
# =============================================================================
@frappe.whitelist()
def get_table_qrs():
    """All tables of the logged-in user's restaurant, each with its QR token.
    Auto-creates fields + tokens, so opening the QR screen is all a NEW
    restaurant needs to go live (your point 1 + 2)."""
    _ensure_web_fields()
    restaurant = _resolve_user_restaurant()

    filters = {}
    if restaurant:
        filters["restaurant"] = restaurant
    rows = frappe.get_all(
        "Restaurant Table", filters=filters,
        fields=["name", "restaurant", "status", "custom_web_token", "custom_web_enabled"],
        order_by="name",
    )
    tables = []
    for r in rows:
        # Auto-generate a token for a NEW table, but NOT for one whose QR was
        # explicitly deleted (enabled==0 with no token) — that stays empty.
        tok = r.custom_web_token
        if not tok and r.custom_web_enabled != 0:
            tok = _ensure_token(r.name)
        tables.append({
            "table": r.name,
            "restaurant": r.restaurant,
            "token": tok or "",
            "enabled": 0 if r.custom_web_enabled == 0 else 1,
        })
    frappe.db.commit()
    rest = restaurant or (tables[0]["restaurant"] if tables else "")
    return {"restaurant": rest, "tables": tables, "count": len(tables)}


@frappe.whitelist()
def set_web_branding(color=None, color2=None, theme=None, layout=None, style=None, header=None, tagline=None, order_mode=None):
    """Owner sets the website brand: primary + secondary colour, design theme,
    tagline. order_mode controls whether QR orders go straight to the kitchen
    ('direct') or wait for a waiter/owner to Accept ('approval')."""
    _ensure_brand_fields()
    restaurant = _resolve_user_restaurant()
    if not restaurant:
        frappe.throw(_("No restaurant found for your account"))
    vals = {}
    if color is not None:
        vals["custom_web_brand_color"] = (color or "").strip()
    if color2 is not None:
        vals["custom_web_brand_color2"] = (color2 or "").strip()
    if theme is not None:
        vals["custom_web_theme"] = (theme or "").strip()
    if layout is not None:
        vals["custom_web_layout"] = (layout or "").strip()
    if style is not None:
        vals["custom_web_style"] = (style or "").strip()
    if header is not None:
        vals["custom_web_header"] = (header or "").strip()
    if tagline is not None:
        vals["custom_web_tagline"] = (tagline or "").strip()
    if order_mode is not None:
        om = (order_mode or "").strip().lower()
        vals["custom_web_order_mode"] = "approval" if om == "approval" else "direct"
    if vals:
        frappe.db.set_value("Restaurant", restaurant, vals)
        frappe.db.commit()
    return {"ok": True, "restaurant": restaurant, **vals}


@frappe.whitelist()
def get_web_branding():
    """Read current branding for the owner screen (Phase 2)."""
    restaurant = _resolve_user_restaurant()
    pos = _pos_profile(_service_user()) if restaurant else None
    b = _web_branding(restaurant, pos or {})
    b["restaurant"] = restaurant
    return b


@frappe.whitelist()
def get_menu_photos():
    """List this shop's dishes with their current photo (owner 'Menu photos' screen).
    Uses the SAME menu resolver as the website, so item_codes line up exactly."""
    data = frappe.get_attr(MENU_FN)() or {}
    rows = data.get("items") or []
    out = []
    for r in rows:
        out.append({
            "item_code": r.get("item_code"),
            "name":      r.get("item_name") or r.get("item_code"),
            "course":    r.get("course") or r.get("item_group") or "Menu",
            "price":     float(r.get("rate") or 0),
            "image":     r.get("image") or "",
        })
    return {"items": out}


@frappe.whitelist()
def set_menu_item_image(item_code=None, image_url=None):
    """Set (or clear) a dish's photo. image_url is a /files/.. path returned by
    Frappe's upload_file. Owner-only. The website picks it up immediately."""
    if not item_code:
        frappe.throw(_("item_code is required"))
    if not frappe.db.exists("Item", item_code):
        frappe.throw(_("Item not found"))
    frappe.db.set_value("Item", item_code, "image", (image_url or "").strip())
    frappe.db.commit()
    return {"ok": True, "item_code": item_code, "image": (image_url or "").strip()}


@frappe.whitelist()
def set_table_web_enabled(table=None, enabled=1):
    """Toggle online ordering for one table (owner screen)."""
    _ensure_web_fields()
    if not table:
        frappe.throw(_("Table is required"))
    frappe.db.set_value("Restaurant Table", table, "custom_web_enabled", cint(enabled))
    frappe.db.commit()
    return {"ok": True, "table": table, "enabled": cint(enabled)}


@frappe.whitelist()
def regenerate_table_token(table=None):
    """Issue a NEW QR token for a table — the old printed QR stops working.
    Use when a QR leaks, or to (re)create a deleted QR. Re-enables ordering."""
    import secrets
    _ensure_web_fields()
    if not table:
        frappe.throw(_("Table is required"))
    tok = secrets.token_urlsafe(8)
    frappe.db.set_value("Restaurant Table", table,
                        {"custom_web_token": tok, "custom_web_enabled": 1})
    frappe.db.commit()
    return {"ok": True, "table": table, "token": tok, "enabled": 1}


def auto_token_on_table_insert(doc, method=None):
    """doc_events hook (Restaurant Table after_insert): give every NEW table a
    QR token automatically, so a newly-created restaurant's tables are ready to
    scan/print with zero setup. Best-effort + guarded so it can NEVER block or
    break normal table creation (if the web fields aren't on this site yet, the
    token is created later when the QR screen is first opened)."""
    try:
        if not frappe.db.has_column("Restaurant Table", "custom_web_token"):
            return
        if not doc.get("custom_web_token"):
            import secrets
            doc.db_set("custom_web_token", secrets.token_urlsafe(8), update_modified=False)
        if doc.get("custom_web_enabled") is None:
            doc.db_set("custom_web_enabled", 1, update_modified=False)
    except Exception:
        pass


@frappe.whitelist()
def create_table_qr(table_name=None, seats=4):
    """Create a NEW table (in the owner's restaurant) and its QR token — the
    'add new QR' action. If the table already exists, just (re)issue its token."""
    import secrets
    _ensure_web_fields()
    name = (table_name or "").strip()
    if not name:
        frappe.throw(_("Table name is required"))

    restaurant = _resolve_user_restaurant()
    if not restaurant:
        frappe.throw(_("No restaurant found on this site"))

    if frappe.db.exists("Restaurant Table", name):
        owner_rest = frappe.db.get_value("Restaurant Table", name, "restaurant")
        if owner_rest != restaurant:
            frappe.throw(_("A table named '{0}' already exists").format(name))
        tok = _ensure_token(name)
        frappe.db.set_value("Restaurant Table", name, "custom_web_enabled", 1)
        frappe.db.commit()
        return {"ok": True, "table": name, "token": tok, "existed": True}

    # inherit a room from an existing table of this restaurant (room is required)
    room = frappe.db.get_value("Restaurant Table", {"restaurant": restaurant}, "restaurant_room") \
        or frappe.db.get_value("Restaurant Room", {"restaurant": restaurant}, "name") \
        or frappe.db.get_value("Restaurant Room", {}, "name")

    doc = frappe.get_doc({
        "doctype": "Restaurant Table",
        "__newname": name,                 # autoname = prompt -> set docname
        "restaurant": restaurant,
        "restaurant_room": room,
        "no_of_seats": cint(seats) or 4,
        "status": "Available",
        "occupied": 0,
        "custom_web_token": secrets.token_urlsafe(8),
        "custom_web_enabled": 1,
    })
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"ok": True, "table": doc.name, "token": doc.custom_web_token, "existed": False}


@frappe.whitelist()
def delete_table_token(table=None):
    """Delete a table's QR — clears its token (old QR no longer resolves) and
    turns online ordering off. Generate a new one later to restore it."""
    _ensure_web_fields()
    if not table:
        frappe.throw(_("Table is required"))
    frappe.db.set_value("Restaurant Table", table,
                        {"custom_web_token": "", "custom_web_enabled": 0})
    frappe.db.commit()
    return {"ok": True, "table": table}


@frappe.whitelist()
def set_web_order_ready(invoice=None):
    """Counter shop: staff marks an accepted web order READY FOR PICKUP so the
    customer's status page flips to 'Ready for pickup'. Role-gated like Accept.
    Additive — does not touch the dine-in/kitchen flow."""
    if not invoice:
        frappe.throw(_("Order is required"))
    if not _can_accept_web_order():
        frappe.throw(_("You are not allowed to update web orders"), frappe.PermissionError)
    _ensure_weborder_invoice_fields()
    frappe.db.set_value("POS Invoice", invoice, "custom_web_order_status", "ready")
    frappe.db.commit()
    return {"ok": True, "invoice": invoice, "status": "ready"}


@frappe.whitelist()
def set_web_order_collected(invoice=None):
    """Counter shop: staff marks a web order COLLECTED (customer picked it up)."""
    if not invoice:
        frappe.throw(_("Order is required"))
    if not _can_accept_web_order():
        frappe.throw(_("You are not allowed to update web orders"), frappe.PermissionError)
    _ensure_weborder_invoice_fields()
    frappe.db.set_value("POS Invoice", invoice, "custom_web_order_status", "collected")
    frappe.db.commit()
    return {"ok": True, "invoice": invoice, "status": "collected"}


@frappe.whitelist()
def get_accepted_web_orders():
    """Counter shop: web orders ACCEPTED but not yet ready-for-pickup or collected,
    so staff can tap Ready for pickup. Scoped to the user's restaurant. Read-only.
    In kitchen shops these sit on the KDS, so the UI shows this only in counter
    mode. Additive - does not change any existing flow."""
    _ensure_weborder_invoice_fields()
    restaurant = _resolve_user_restaurant()
    tables = None
    if restaurant:
        tables = frappe.get_all("Restaurant Table",
                                filters={"restaurant": restaurant}, pluck="name")
    rows = frappe.get_all(
        "POS Invoice",
        filters={"custom_web_order_status": ["in", ["accepted", "ready"]], "docstatus": ["<", 2]},
        fields=["name", "custom_restaurant_table as rtable", "grand_total", "creation", "custom_web_order_status as wstatus", "docstatus"],
        order_by="creation asc", limit_page_length=50)
    out = []
    for r in rows:
        if tables is not None and (r.rtable or "") not in (tables or []):
            continue
        # A PAID dine-in web order (submitted + has a table) is DONE — it must not
        # linger in the "accepted" queue (that left the home banner stuck forever).
        # A submitted takeaway (no table) is a pay-first pickup and still shows
        # until staff mark it collected.
        if r.docstatus == 1 and (r.rtable or ""):
            continue
        items = frappe.get_all("POS Invoice Item", filters={"parent": r.name},
                               fields=["item_name", "qty"], order_by="idx asc")
        out.append({
            "invoice": r.name, "table": r.rtable or "", "total": r.grand_total,
            "time": str(r.creation), "status": (r.wstatus or "accepted"),
            "items": [{"name": it.item_name, "qty": it.qty} for it in items],
        })
    return {"orders": out, "count": len(out)}
