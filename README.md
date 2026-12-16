# Bit2Shop — Complete

Source backup of the Bit2Shop / EasyPOS restaurant platform.

## Contents

| Folder | What it is |
|---|---|
| `backend/` | Frappe custom app **`aidots_hospitality`** — the server code that runs on Azure (restaurant + retail operations, tenant provisioning, QR web ordering). Pulled from the live server on **2026-12-16** (latest code, files dated Dec 6–10, 2026). |
| `order-website/` | Standalone customer **QR table-ordering website** (scan → order → track). Static site: `index.html`, `js/`, `css/`. The same site is also served live from `backend/aidots_hospitality/public/qr/`. |

## Important

- **No secrets are committed.** `site_config.json`, `.env`, database dumps (`*.sql`), keys and the Frappe `backup/` folder are excluded via `.gitignore`. Those live only on the server.
- **The mobile app (Flutter) is a separate repo** — `SmartYash123/easypos-pos-mobile`.

## Deploying the backend

1. Edit code here, commit, push.
2. On the Azure server, pull into `~/frappe-bench/apps/aidots_hospitality` and restart bench.

This keeps the server code backed up and version-tracked instead of living only on the server.
