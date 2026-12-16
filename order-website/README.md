# EasyPOS — QR Table Ordering Website

A standalone, mobile-first customer website for **scan → order → track**. A diner
scans the QR on their table, browses that restaurant's menu, places an order, and
tracks it live. Designed to feed orders into the **existing EasyPOS backend/app**.

> **This project touches NOTHING in your Flutter app, APK, or backend.** It is a
> separate static website. Your existing functionality cannot break because no
> existing file is modified.

---

## How to run (right now, no setup)

Just open **`index.html`** in any browser (double-click it).

Preview different restaurants / tables via the QR token in the URL:

| URL | Shows |
|-----|-------|
| `index.html?t=demo-jannah-05` | Jannah Burger · Table 05 (orange theme) |
| `index.html?t=demo-greenleaf-12` | Green Leaf Cafe · Table 12 (green theme) |

Opening `index.html` with no token defaults to Jannah Burger.

The whole customer flow works on demo data: landing → menu (search, categories,
veg/non-veg, sold-out, variants, add-ons, special instructions) → cart → place
order → **live status** (Placed → Preparing → Ready → Served) → review funnel
(4–5★ → Google, 1–3★ → private feedback). Quick actions: Call Waiter, Request
Bill, Water, WiFi.

---

## Files

```
easypos-qr-web/
├─ index.html          app shell (all screens)
├─ css/styles.css      full responsive design system ("Warm Table" theme)
├─ js/config.js        QR token → restaurant + per-restaurant theming
├─ js/menu-data.js     DEMO menu (stand-in for the bridge response)
├─ js/api.js           ★ DATA LAYER — the only file that talks to the backend
└─ js/app.js           UI + interactions
```

---

## How multiple restaurants work (one website)

Every table QR opens the **same website** with a different token:

```
https://order.<yourdomain>/?t=<opaque-token>
```

The token is an **opaque code** stored on the table record. The backend bridge
resolves it to **Restaurant → Branch → Table** and returns that restaurant's
brand + menu. So one website serves all your clients; the QR decides which
restaurant's menu and colours load. No per-restaurant website, no code changes —
you just print one QR sticker per table.

Use an opaque token (not `/restaurantA/table5`) so it can't be guessed or edited
to jump to another restaurant, and a lost QR sheet can be disabled/rotated.

---

## Going live — connect to the backend "bridge"

The backend work is **new, additive** code in the existing `aidots_hospitality`
Frappe app: a small set of **guest-safe** endpoints that run as **one service
account** (a QR customer has no login, no POS Profile, no day-session, so they
cannot call the app's own endpoints directly).

Edit **only `js/api.js`** — replace each demo body with a `fetch()` to the bridge.
Keep the return shapes identical and the rest of the site keeps working.

| Website function | Bridge endpoint to build | Does |
|---|---|---|
| `getMenu()` | `get_web_menu(token)` | menu for that restaurant/branch (incl. veg, sold-out, variants, add-ons, images) |
| `placeOrder()` | `place_web_order(token, items, customer?, client_ref)` | **server re-prices every line + computes GST**, validates table, checks day-session, creates the order as **pending (one-tap waiter accept)**, then fires the KOT |
| `getOrderStatus()` | `get_web_order_status(order_ref)` | live status from the same KOT the kitchen updates |
| `requestService()` | `request_service(token, type)` | call-waiter / request-bill notification the app shows |
| `submitReview()` | `submit_web_review(token, rating, comment?)` | review funnel (Google vs private) |

### Security rules the bridge MUST enforce
1. **Never trust client prices** — recompute every amount + GST server-side from the real menu.
2. **Idempotency** — `client_ref` so a double-tap/retry never creates two orders.
3. **Isolation** — a token maps to exactly one restaurant/branch/table; one restaurant can never see another's orders.
4. **Rate-limit** per table/IP to stop spam.
5. **Ordering on/off per branch** — if the POS day-session isn't open, return "not taking orders".

---

## Recommended v1 scope
scan → menu (veg/sold-out) → cart → place order → **waiter one-tap accept** →
appears on the table + kitchen → pay at counter → review funnel. Call-waiter /
request-bill included. **Phase 2:** online payment, multiple languages.

---

## Theme
"Warm Table" — happy, appetizing, modern. Warm cream canvas, white rounded cards,
soft shadows, vivid orange accent (per-restaurant overridable via `config.js`),
Poppins + Inter fonts. Light theme by design (customer-facing, bright & friendly).
Per-restaurant brand colours are applied at runtime from `config.js`.
