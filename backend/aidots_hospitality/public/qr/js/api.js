/* =========================================================================
   api.js — DATA LAYER (the ONLY file that talks to the backend)
   -------------------------------------------------------------------------
   Two modes, chosen automatically in config.js:
     • DEMO  (opened as a local file)  -> returns the sample data below.
     • LIVE  (served from the backend) -> calls the guest-safe "bridge"
       endpoints in aidots_hospitality.web_ordering (see backend-bridge/).

   The bridge is NEW, additive backend code. The Flutter app / APK are never
   touched. Return shapes are identical in both modes, so the UI never changes.
   ========================================================================= */
(function () {
  'use strict';

  const DEMO_DELAY = 420;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  function cfg() { return window.APP_CONFIG; }

  // ---- bridge call helper (LIVE) ----
  const METHOD = 'aidots_hospitality.web_ordering'; // VERIFY: matches web_ordering.py location
  async function call(fn, params, httpMethod) {
    const base = cfg().backendBase + '/api/method/' + METHOD + '.' + fn;
    let url = base, opts = { headers: { 'Accept': 'application/json' } };
    if ((httpMethod || 'GET') === 'GET') {
      const qs = new URLSearchParams(params || {}).toString();
      if (qs) url += '?' + qs;
    } else {
      opts.method = 'POST';
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(params || {});
    }
    const res = await fetch(url, opts);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    return data.message !== undefined ? data.message : data;
  }

  // ---- idempotency key for the current cart submission ----
  function clientRef() {
    let r;
    try { r = sessionStorage.getItem('easypos_client_ref'); } catch (e) {}
    if (!r) { r = 'web-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);
      try { sessionStorage.setItem('easypos_client_ref', r); } catch (e) {} }
    return r;
  }
  function clearClientRef() { try { sessionStorage.removeItem('easypos_client_ref'); } catch (e) {} }

  const API = {

    /* ---- 1. MENU — bridge: get_web_menu(token) ---- */
    async getMenu() {
      if (cfg().live) {
        const m = await call('get_web_menu', { token: cfg().token }, 'GET');
        return m; // { orderingOpen, restaurant:{name,table,currency}, courses, items }
      }
      await wait(DEMO_DELAY);
      const r = cfg().restaurant;
      if (!r.orderingOpen) return { orderingOpen: false, courses: [], items: [] };
      const data = window.MENU_DATA[r.menuKey] || window.MENU_DATA.jannah;
      return { orderingOpen: true, courses: data.courses, items: data.items };
    },

    /* ---- 2. PLACE ORDER — bridge: place_web_order(token, items, customer?, client_ref) ---- */
    async placeOrder(order) {
      if (cfg().live) {
        const ref = clientRef();
        const res = await call('place_web_order', {
          token: cfg().token, client_ref: ref,
          customer: order.customer || '',
          items: JSON.stringify(order.items)
        }, 'POST');
        if (res && res.orderId) {
          // Scope the saved order id to THIS table's token (like cart_<token>),
          // so opening a DIFFERENT table's QR never restores + shows the previous
          // table's order under the new table's header. The kitchen/invoice were
          // always correct; only the customer status screen leaked across tables.
          try { localStorage.setItem('easypos_web_order_id_' + cfg().token, res.orderId); } catch (e) {}
          clearClientRef();
        }
        return res;
      }
      await wait(650);
      const id = 'W' + Math.floor(100 + Math.random() * 900);
      const rec = { id, token: cfg().token, status: 'placed', placedAt: Date.now(),
        items: order.items.map((it) => ({ name: it.name, qty: it.qty, status: 'queue' })), total: order.total };
      try { localStorage.setItem('easypos_web_order_' + cfg().token, JSON.stringify(rec)); } catch (e) {}
      return { ok: true, orderId: id, etaMins: 15 };
    },

    /* ---- 3. ORDER STATUS — bridge: get_web_order_status(order_ref) ---- */
    async getOrderStatus() {
      if (cfg().live) {
        // Per-table key only. We do NOT adopt the old GLOBAL key: it may belong
        // to a different table, which is exactly the cross-table leak this fixes.
        // Just drop it so it can never resurface on the wrong table's screen.
        let id;
        try {
          id = localStorage.getItem('easypos_web_order_id_' + cfg().token);
          if (localStorage.getItem('easypos_web_order_id')) localStorage.removeItem('easypos_web_order_id');
        } catch (e) {}
        if (!id) return null;
        return await call('get_web_order_status', { order_ref: id, token: cfg().token }, 'GET');
      }
      await wait(300);
      let rec; try { rec = JSON.parse(localStorage.getItem('easypos_web_order_' + cfg().token) || 'null'); } catch (e) { rec = null; }
      if (!rec) return null;
      const mins = (Date.now() - rec.placedAt) / 60000;
      let status = 'placed';
      if (mins > 0.15) status = 'preparing';
      if (mins > 1.2) status = 'ready';
      if (mins > 2.5) status = 'served';
      rec.status = status;
      rec.items = rec.items.map((it, i) => {
        let s = 'queue';
        if (status === 'preparing') s = i === 0 ? 'prep' : 'queue';
        if (status === 'ready' || status === 'served') s = 'ready';
        return Object.assign({}, it, { status: s });
      });
      return rec;
    },

    /* ---- 4. CALL WAITER / BILL — bridge: request_service(token, type) ---- */
    async requestService(type) {
      if (cfg().live) { try { return await call('request_service', { token: cfg().token, type: type }, 'POST'); } catch (e) { return { ok: false }; } }
      await wait(400); return { ok: true, type: type };
    },

    /* ---- 5. REVIEW — bridge: submit_web_review(token, rating, comment?) ---- */
    async submitReview(rating, comment) {
      if (cfg().live) {
        try { return await call('submit_web_review', { token: cfg().token, rating: rating, comment: comment || '' }, 'POST'); }
        catch (e) { return { ok: false, goGoogle: rating >= 4, url: '' }; }
      }
      await wait(400);
      return { ok: true, goGoogle: rating >= 4, url: cfg().restaurant.googleReviewUrl };
    },

    /* ---- 6. VIEW BILL — bridge: get_web_bill(token) ---- */
    async getBill() {
      if (cfg().live) {
        try { return await call('get_web_bill', { token: cfg().token }, 'GET'); }
        catch (e) { return { ok: false }; }
      }
      await wait(400);
      let rec; try { rec = JSON.parse(localStorage.getItem('easypos_web_order_' + cfg().token) || 'null'); } catch (e) { rec = null; }
      const items = (rec && rec.items || []).map((it) => ({ item_name: it.name, qty: it.qty, rate: 0, amount: 0 }));
      return { ok: true, empty: items.length === 0, table: cfg().restaurant.tableLabel,
        bill_no: (rec && rec.id) || '', shop_name: cfg().restaurant.restaurantName,
        items: items, total: (rec && rec.total) || 0, upi_id: 'demo@upi', paid: false };
    }
  };

  window.API = API;
})();
