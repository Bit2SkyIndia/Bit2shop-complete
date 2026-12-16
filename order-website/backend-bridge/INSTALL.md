# Web Ordering Bridge — Install Guide

Deploy the QR ordering **bridge** on a restaurant's Frappe site (e.g.
`meistani-ichai.20-244-105-64.sslip.io`). Everything here is **additive** — no
existing app/backend file is modified, so the Flutter app and APK are untouched.

> Because the bridge lives inside the `aidots_hospitality` app, **every new
> restaurant you provision gets it automatically.** You only do steps 2–5 per
> new site (config + tokens + the shared website files), never new code.

---

## 0. Before you start — the 3 VERIFY points
Open `web_ordering.py` and confirm these against your real code (search "VERIFY"):
1. The dotted paths `SYNC_ORDER`, `GENERATE_KOT`, `ORDER_DETAIL` exist.
2. The menu function path `...api.menu.get_active_menu`.
3. The argument names of your `sync_order` (items/customer/order_type/table/…).
If any differ, fix them in `web_ordering.py` only.

---

## 1. Add the bridge file
Copy `web_ordering.py` to:
```
~/frappe-bench/apps/aidots_hospitality/aidots_hospitality/web_ordering.py
```
This makes the endpoints live at
`/api/method/aidots_hospitality.web_ordering.<fn>`.

## 2. Create the service user (runs the web orders)
Pick (or create) a user that has a **POS Profile** + restaurant roles — e.g. the
owner, or a dedicated `web@<shop>`. Then point the bridge at it:
```bash
cd ~/frappe-bench
bench --site meistani-ichai.20-244-105-64.sslip.io set-config web_ordering_service_user "owner@example.com"
bench --site meistani-ichai.20-244-105-64.sslip.io set-config web_ordering_auto_fire 1
```
`web_ordering_auto_fire 1` = web orders go straight to the kitchen (KOT fires).
Set it to `0` if you want a waiter to fire the KOT from the app instead.

> **A POS day-session must be OPEN** for that POS Profile for orders to succeed
> (same rule as the app). If it's closed, the website shows "not taking orders".

## 3. Reload
```bash
bench --site meistani-ichai.20-244-105-64.sslip.io clear-cache
bench restart
```

## 4. Add QR fields + generate table tokens
```bash
bench --site meistani-ichai.20-244-105-64.sslip.io console
>>> exec(open('apps/aidots_hospitality/web_ordering_setup.py').read())
```
(Place `setup_web_ordering.py` at that path first, or just paste its contents.)
It adds `custom_web_token` + `custom_web_enabled` to Restaurant Table, gives each
table a token, and **prints the QR link for every table**. Print those links as
QR codes and stick one on each table.

## 5. Host the website on the same site (no CORS needed)
Copy the website files into the app's public folder:
```
apps/aidots_hospitality/aidots_hospitality/public/qr/
   ├─ index.html
   ├─ css/styles.css
   └─ js/ (config.js, menu-data.js, api.js, app.js)
```
Then:
```bash
bench build --app aidots_hospitality
```
It is now served at:
```
https://<site>/assets/aidots_hospitality/qr/index.html?t=<token>
```
Because it's the **same origin** as the API, the website calls the bridge with
zero CORS setup. (The site auto-switches to LIVE mode when served over https.)

**Optional — a pretty `/order` URL.** Append one line to the app's
`hooks.py` (additive, safe):
```python
website_route_rules = [
    {"from_route": "/order", "to_route": "/assets/aidots_hospitality/qr/index.html"},
]
```
Then the QR can read `https://<site>/order?t=<token>` (as the setup script prints).

## 6. Test
```bash
# menu (should return JSON, not 403)
curl "https://<site>/api/method/aidots_hospitality.web_ordering.get_web_menu?token=<TOKEN>"
```
Then open the website link on your phone, add items, Place Order — the order
should appear on that table in the app and the KOT on the Kitchen Display.

---

## Menu richness (veg / non-veg / sold-out / variants)
The bridge reads these **if** your menu function returns them
(`custom_veg_nonveg`, `custom_sold_out`, `variants`, `add_ons`). If it doesn't,
items still work — they just won't show a veg mark / sold-out ribbon. To enable:
add those custom fields on Item and include them in `get_active_menu`'s output.

## Security (already built into the bridge)
- Prices + GST are **recomputed server-side** — client prices are ignored.
- `client_ref` idempotency — a double-tap never creates two orders.
- One token = one restaurant/branch/table — no cross-restaurant access.
- Light rate-limit per table.
- Per-table on/off via `custom_web_enabled`.

## Rollback (if ever needed)
Delete `web_ordering.py`, unset the two config keys, `bench restart`. Nothing
else was changed.
