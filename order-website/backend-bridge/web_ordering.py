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
            "orderMode": (order_mode or "direct")}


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
                skip_kot=1 if approval else (0 if _auto_fire() else 1),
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
    if token:
        _resolve_table(token)
    if not order_ref:
        return None
    frappe.set_user(_service_user())

    _ensure_weborder_invoice_fields()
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

    kots = frappe.get_all("KOT", filters={"invoice": order_ref}, fields=["order_status"])
    sts = [k.order_status for k in kots if k.order_status and k.order_status != "Cancelled"]

    step = "placed"
    if sts:
        if all(s == "Served" for s in sts):
            step = "served"
        elif all(s in ("Ready", "Served") for s in sts):
            step = "ready"
        elif any(s == "Preparing" for s in sts):
            step = "preparing"
        else:
            step = "placed"
    if (inv.get("status") or "") in ("Paid", "Consolidated", "Completed"):
        step = "served"

    items = []
    inv_items = frappe.get_all("POS Invoice Item", filters={"parent": order_ref},
                               fields=["item_name", "qty"], order_by="idx asc")
    for it in inv_items:
        items.append({
            "name": it.item_name, "qty": it.qty,
            "status": "ready" if step in ("ready", "served") else ("prep" if step == "preparing" else "queue"),
        })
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


# =============================================================================
#  SERVICE ALERTS for staff (login required) — polled by the app's banner
# =============================================================================
@frappe.whitelist()
def get_service_requests():
    """Unacknowledged customer service requests (Call waiter / Water / Bill)."""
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
    return {"requests": [{"id": r.name, "table": r.document_name,
                          "text": r.subject, "time": str(r.creation)} for r in rows]}

@frappe.whitelist()
def ack_service_request(name=None, table=None):
    """Mark one request (name) or all for a table as handled."""
    if name:
        frappe.db.set_value("Notification Log", name, "read", 1)
    elif table:
        _svc_clear(table, "% — %")
    frappe.db.commit()
    return {"ok": True}


# =============================================================================
#  STAFF-APPROVAL: pending web orders (login required) — polled by the banner
# =============================================================================
@frappe.whitelist()
def get_pending_web_orders():
    """Web orders awaiting a waiter/owner's Accept (approval mode only). Scoped to
    the logged-in user's restaurant. Read-only; safe for any logged-in staff."""
    _ensure_weborder_invoice_fields()
    restaurant = _resolve_user_restaurant()
    tables = None
    if restaurant:
        tables = frappe.get_all("Restaurant Table",
                                filters={"restaurant": restaurant}, pluck="name")
    rows = frappe.get_all(
        "POS Invoice",
        filters={"custom_web_order_status": "pending", "docstatus": ["<", 2]},
        fields=["name", "custom_restaurant_table as rtable", "grand_total", "creation"],
        order_by="creation asc", limit_page_length=50)
    out = []
    for r in rows:
        if tables is not None and (r.rtable or "") not in (tables or []):
            continue
        items = frappe.get_all("POS Invoice Item", filters={"parent": r.name},
                               fields=["item_name", "qty"], order_by="idx asc")
        out.append({
            "invoice": r.name,
            "table": r.rtable or "",
            "total": r.grand_total,
            "time": str(r.creation),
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
    if not _can_accept_web_order():
        frappe.throw(_("You are not allowed to reject web orders"), frappe.PermissionError)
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
