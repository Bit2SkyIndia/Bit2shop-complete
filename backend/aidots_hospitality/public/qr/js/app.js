/* =========================================================================
   app.js — Bit2Shop QR ordering (redesigned to mockup). Vanilla JS, no build.
   ========================================================================= */
(function () {
  'use strict';
  const cfg = window.APP_CONFIG, R = cfg.restaurant;
  let CUR = R.currency || '₹';
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.prototype.slice.call((el || document).querySelectorAll(s));
  const money = (n) => CUR + Math.round(n).toLocaleString('en-IN');
  const esc = (s) => (s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const haptic = (ms) => { try { if (navigator.vibrate) navigator.vibrate(ms || 8); } catch (e) {} };

  const st = {
    courses: [], items: [], course: 'all', search: '', vegOnly: false, layout: 'grid',
    cart: load(), sheetItem: null, sheetSel: null, timer: null, svcOn: {}
  };
  function load() { try { return dedupe(JSON.parse(localStorage.getItem('cart_' + cfg.token) || '[]')); } catch (e) { return []; } }
  // merge any duplicate lines (same signature) — heals carts saved by the old
  // stepper bug that pushed a new line per tap instead of incrementing qty.
  function dedupe(arr) { const m = {}, out = []; (arr || []).forEach(l => { if (m[l.sig]) m[l.sig].qty += l.qty; else { m[l.sig] = l; out.push(l); } }); return out; }
  function save() { try { localStorage.setItem('cart_' + cfg.token, JSON.stringify(st.cart)); } catch (e) {} }

  function show(id) { $$('.screen').forEach(s => s.classList.remove('active')); $('#' + id).classList.add('active'); window.scrollTo(0, 0); cartbar(); }
  function toast(m, ic) {
    const w = $('#toasts'), t = document.createElement('div'); t.className = 'toast';
    t.innerHTML = (ic ? '<span>' + ic + '</span>' : '') + '<span>' + m + '</span>'; w.appendChild(t);
    setTimeout(() => { t.style.transition = '.3s'; t.style.opacity = '0'; t.style.transform = 'translateY(10px)'; }, 2000);
    setTimeout(() => t.remove(), 2400);
  }

  /* ---------- brand ---------- */
  function initBrand() {
    $('#h-logo').textContent = R.logoText; $('#h-name').textContent = R.restaurantName;
    $('#h-table').textContent = R.tableLabel;
    $('#m-sub').textContent = R.tableLabel + ' · ' + R.restaurantName;
    $('#c-sub').textContent = R.tableLabel;
    const tl = $('#l-tagline'); if (tl && R.tagline) tl.textContent = R.tagline;
  }
  function applyServer(sr) {
    if (sr.name) { R.restaurantName = sr.name; R.logoText = sr.name.trim().charAt(0).toUpperCase() || 'R'; }
    if (sr.table) R.tableLabel = sr.table;
    if (sr.currency) CUR = ({ INR: '₹' })[sr.currency] || sr.currency || CUR;
    if (sr.layout) st.layout = (sr.layout === 'list') ? 'list' : 'grid'; // menu layout
    if (sr.style) applyStyle(sr.style);               // card shape style
    applyHeader(sr.header);                            // header style (flat|band)
    if (sr.theme) applyTheme(sr.theme);               // design template (warm/fresh/bold/minimal)
    if (sr.brand) applyBrandColor(sr.brand, sr.brand2, sr.theme === 'bold' || sr.theme === 'charcoal'); // primary + optional secondary
    if (sr.tagline) { R.tagline = sr.tagline; }       // used by initBrand
    initBrand();
    if (sr.logo) applyLogo(sr.logo);                  // per-restaurant logo image
    document.title = R.restaurantName + ' — Order';
  }

  // ---- per-restaurant theming (Phase 1) ----
  function _hex(h) { h = (h || '').trim(); if (h && h[0] !== '#') h = '#' + h; return /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(h) ? h : ''; }
  function _rgb(h) { h = h.slice(1); if (h.length === 3) h = h.split('').map(c => c + c).join(''); return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]; }
  function _hx(rgb) { return '#' + rgb.map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join(''); }
  function _mix(a, b, t) { return [0, 1, 2].map(i => a[i] + (b[i] - a[i]) * t); }
  function applyBrandColor(hexIn, hex2In, isDark) {
    const hex = _hex(hexIn); if (!hex) return;
    const c = _rgb(hex), W = [255, 255, 255], K = [0, 0, 0], root = document.documentElement.style;
    const hex2 = _hex(hex2In);
    root.setProperty('--brand', hex);
    root.setProperty('--brand2', hex2 || _hx(_mix(c, W, 0.18)));          // secondary (owner-set) or auto-lighter
    root.setProperty('--brandPress', _hx(_mix(c, K, 0.18)));              // darker (pressed)
    root.setProperty('--brandSoft', _hx(_mix(c, isDark ? [38, 40, 46] : W, isDark ? 0.76 : 0.88))); // soft tint
    const m = document.querySelector('meta[name="theme-color"]'); if (m) m.setAttribute('content', hex);
  }
  // Design templates — base canvas/surface/text tones; the brand colour is the accent on top.
  var THEMES = {
    warm:     { bg: '#FFF9F4', panel: '#FAF8F6', surface: '#FFFFFF', hair: '#ECE8E4', ink: '#241F1B', ink2: '#8A827B', ink3: '#B8B0A8', body: '#EFEDEA' },
    fresh:    { bg: '#F4FBF6', panel: '#F1F8F3', surface: '#FFFFFF', hair: '#E2EEE6', ink: '#1A2B20', ink2: '#6E7F74', ink3: '#AAB8AF', body: '#E7F0EA' },
    bold:     { bg: '#17181B', panel: '#1E2024', surface: '#202227', hair: '#2E3137', ink: '#F2F2F0', ink2: '#A0A4AC', ink3: '#6C7079', body: '#0F0F11' },
    minimal:  { bg: '#FFFFFF', panel: '#F7F7F7', surface: '#FFFFFF', hair: '#ECECEC', ink: '#1A1A1A', ink2: '#777777', ink3: '#B5B5B5', body: '#EDEDED' },
    sunset:   { bg: '#FFF4EC', panel: '#FBEDE3', surface: '#FFFFFF', hair: '#F0DECE', ink: '#2A1E16', ink2: '#8A7560', ink3: '#C2AE9A', body: '#F2E6DA' },
    ocean:    { bg: '#F0F6FA', panel: '#EAF2F7', surface: '#FFFFFF', hair: '#DCE7EE', ink: '#15222B', ink2: '#5E7483', ink3: '#A3B4C0', body: '#E2EDF3' },
    mocha:    { bg: '#F7F1EA', panel: '#F1E9DF', surface: '#FFFFFF', hair: '#E6D8C9', ink: '#2B211A', ink2: '#847262', ink3: '#BCA996', body: '#EBE0D3' },
    charcoal: { bg: '#1B1C20', panel: '#232429', surface: '#272930', hair: '#34363D', ink: '#EDEDEF', ink2: '#9A9EA8', ink3: '#6A6E78', body: '#121316' }
  };
  function applyTheme(name) {
    var t = THEMES[name]; if (!t) return;
    var r = document.documentElement.style;
    ['bg', 'panel', 'surface', 'hair', 'ink', 'ink2', 'ink3'].forEach(function (k) { r.setProperty('--' + k, t[k]); });
    document.body.style.background = t.body;
  }
  // Card SHAPE style (rounded | doublecorner | curved | sharp) — a class on .app
  function applyStyle(name) {
    var app = document.getElementById('app'); if (!app) return;
    ['rounded', 'doublecorner', 'curved', 'sharp'].forEach(function (s) { app.classList.remove('style-' + s); });
    app.classList.add('style-' + (name || 'rounded'));
  }
  // HEADER style (flat | band) — two-tone gradient header card — a class on .app
  function applyHeader(name) {
    var app = document.getElementById('app'); if (!app) return;
    ['flat', 'band'].forEach(function (s) { app.classList.remove('header-' + s); });
    app.classList.add('header-' + (name || 'flat'));
  }
  function applyLogo(url) {
    const full = /^https?:/.test(url) ? url : (cfg.backendBase || '') + url;
    const el = $('#h-logo'); if (el) { el.textContent = ''; el.style.background = '#fff'; el.style.overflow = 'hidden'; el.innerHTML = '<img src="' + full + '" alt="" style="width:100%;height:100%;object-fit:cover">'; }
  }

  /* ---------- menu ---------- */
  async function loadMenu() {
    let res;
    try {
      res = await window.API.getMenu();
    } catch (e) {
      // Never leave the page stuck on "Loading…": show a clear message + retry.
      $('#h-open').textContent = '● Couldn’t load';
      $('#h-open').style.color = 'var(--ink2)';
      $('#pop-scroll').innerHTML = '';
      $('#menu-list').innerHTML = empty('📶', 'Could not load the menu',
        'Please check your connection and try again.') +
        '<div class="px"><button class="btn" id="retry">Retry</button></div>';
      var rb = $('#retry'); if (rb) rb.onclick = loadMenu;
      return;
    }
    if (res.restaurant) applyServer(res.restaurant);
    if (!res.orderingOpen) {
      $('#h-open').textContent = '● Not taking online orders right now';
      $('#h-open').style.color = 'var(--ink2)';
      $('#menu-list').innerHTML = empty('😴', "Online ordering is off", "Please call a waiter — they'll help you order.");
      $('#pop-scroll').innerHTML = ''; return;
    }
    st.items = res.items || []; st.courses = res.courses || [];
    renderPopular(); renderTabs(); renderMenu();
  }
  function empty(ic, h, p) { return '<div class="empty"><div class="ic">' + ic + '</div><h3>' + h + '</h3><div>' + p + '</div></div>'; }
  const hasOpts = i => (i.variants && i.variants.length) || (i.addOns && i.addOns.length);
  const dupeName = i => !i.desc || i.desc.trim().toLowerCase() === (i.name || '').trim().toLowerCase();
  const find = id => st.items.find(i => i.id === id);
  const qInCart = id => st.cart.filter(l => l.itemId === id).reduce((s, l) => s + l.qty, 0);

  function renderPopular() {
    const pool = st.items.filter(i => !i.soldOut);
    const starred = pool.filter(i => (i.tagline || '').indexOf('★') >= 0);
    const list = (starred.length ? starred : pool).slice(0, 8);
    $('#pop-scroll').innerHTML = list.map(i => {
      const n = qInCart(i.id);
      let ctrl;
      if (i.soldOut) ctrl = '<div class="add">Sold out</div>';
      else if (n > 0 && !hasOpts(i)) ctrl = '<div class="step"><button data-dec="' + i.id + '">−</button><span class="q">' + n + '</span><button data-inc="' + i.id + '">+</button></div>';
      else if (n > 0) ctrl = '<button class="add" data-open="' + i.id + '">' + n + ' · Add</button>';
      else ctrl = '<button class="add" data-pop="' + i.id + '">Add</button>';
      return '<div class="pop">' + photo(i, 'thumb') +
        '<div class="nm"><span class="' + (i.veg ? 'veg' : 'nonveg') + '" style="margin-right:5px;vertical-align:-2px"></span>' + i.name + '</div>' +
        '<div class="pr">' + money(i.price) + '</div>' + ctrl + '</div>';
    }).join('') || '<div class="muted px">No items yet</div>';
  }

  function renderTabs() {
    const counts = {}; st.items.forEach(i => { const c = i.course || 'Menu'; counts[c] = (counts[c] || 0) + 1; });
    const all = [{ k: 'all', l: 'All', c: st.items.length }].concat(st.courses.map(c => ({ k: c, l: c, c: counts[c] || 0 })));
    $('#tabs').innerHTML = all.map(c =>
      '<button class="tab ' + (st.course === c.k ? 'on' : '') + '" data-course="' + c.k + '">' + c.l + ' <span class="c">' + c.c + '</span></button>'
    ).join('');
  }

  function renderMenu() {
    const list = $('#menu-list'); let items = st.items.slice();
    if (st.vegOnly) items = items.filter(i => i.veg);
    if (st.search) { const q = st.search.toLowerCase(); items = items.filter(i => i.name.toLowerCase().includes(q) || (i.desc || '').toLowerCase().includes(q)); }
    if (st.course !== 'all' && !st.search) items = items.filter(i => i.course === st.course);
    if (!items.length) { list.innerHTML = empty('🔍', 'Nothing here', 'Try another search, category or turn off Veg only.'); return; }
    const grid = st.layout !== 'list';
    const render = grid ? itemsHtml : itemsList;
    const wrap = grid ? (h) => '<div class="menu-grid">' + h + '</div>' : (h) => h;
    let html = '';
    if (st.search) html = wrap(render(items));
    else {
      const courses = st.course === 'all' ? st.courses : [st.course];
      courses.forEach(c => { const inC = items.filter(i => i.course === c); if (!inC.length) return; html += '<div class="cathead">' + c + '</div>' + wrap(render(inC)); });
    }
    list.innerHTML = html;
  }

  // dish photo cell — shows the image; falls back to a tasteful emoji placeholder
  // when the dish has no photo OR the image fails to load (onerror removes the img).
  function photo(i, cls, open) {
    const emoji = i.emoji || '🍽️';
    const ph = '<span class="ph">' + emoji + '</span>';
    const img = i.image ? '<img src="' + i.image + '" loading="lazy" alt="" onerror="this.remove()">' : '';
    const op = open ? ' data-open="' + i.id + '"' : '';
    return '<div class="' + cls + '"' + op + '>' + ph + img + '</div>';
  }

  function itemsHtml(items) {
    return items.map(i => {
      const n = qInCart(i.id), veg = '<span class="' + (i.veg ? 'veg' : 'nonveg') + '"></span>';
      let ctrl;
      if (i.soldOut) ctrl = '<div class="add">Sold out</div>';
      else if (n > 0 && !hasOpts(i)) ctrl = '<div class="step"><button data-dec="' + i.id + '">−</button><span class="q">' + n + '</span><button data-inc="' + i.id + '">+</button></div>';
      else if (n > 0) ctrl = '<button class="add" data-open="' + i.id + '">' + n + ' · Add</button>';
      else ctrl = '<button class="add" data-item="' + i.id + '">Add</button>';
      return '<div class="mcard ' + (i.soldOut ? 'soldout' : '') + '" data-open="' + i.id + '">' +
        photo(i, 'mc-img') +
        '<div class="mc-top">' + veg + '<span class="mc-name">' + i.name + '</span>' + (i.soldOut ? '<span class="soldtag">SOLD OUT</span>' : '') + '</div>' +
        (i.tagline ? '<div class="mc-tag">' + i.tagline + '</div>' : '') +
        (dupeName(i) ? '' : '<div class="mc-desc">' + i.desc + '</div>') +
        '<div class="mc-price">' + money(i.price) + (hasOpts(i) ? ' <span style="font-weight:500;font-size:11px;color:var(--ink2)">· customisable</span>' : '') + '</div>' +
        '<div class="mc-foot">' + ctrl + '</div>' +
      '</div>';
    }).join('');
  }

  // compact single-column list layout (owner can choose this instead of grid)
  function itemsList(items) {
    return items.map(i => {
      const n = qInCart(i.id), veg = '<span class="' + (i.veg ? 'veg' : 'nonveg') + '"></span>';
      let ctrl;
      if (i.soldOut) ctrl = '<div class="add">Sold out</div>';
      else if (n > 0 && !hasOpts(i)) ctrl = '<div class="step"><button data-dec="' + i.id + '">−</button><span class="q">' + n + '</span><button data-inc="' + i.id + '">+</button></div>';
      else if (n > 0) ctrl = '<button class="add" data-open="' + i.id + '">' + n + ' · Add</button>';
      else ctrl = '<button class="add" data-item="' + i.id + '">Add</button>';
      return '<div class="item">' +
        photo(i, 'it-img', true) +
        '<div class="info" data-open="' + i.id + '">' +
          '<div class="tr">' + veg + '<span class="nm">' + i.name + '</span>' + (i.soldOut ? '<span class="soldtag">SOLD OUT</span>' : '') + '</div>' +
          (i.tagline ? '<div class="tag">' + i.tagline + '</div>' : '') +
          (dupeName(i) ? '' : '<div class="each">' + i.desc + '</div>') +
          '<div class="pr">' + money(i.price) + (hasOpts(i) ? ' <span class="each" style="font-weight:500">· customisable</span>' : '') + '</div>' +
        '</div><div class="ctr">' + ctrl + '</div></div>';
    }).join('');
  }

  /* ---------- cart ops ---------- */
  function makeLine(i, v, ad, note, qty) {
    const base = v ? v.price : i.price, add = ad.reduce((s, a) => s + a.price, 0);
    const sig = i.id + '|' + (v ? v.name : '') + '|' + ad.map(a => a.name).sort().join(',') + '|' + (note || '');
    return { sig, itemId: i.id, name: i.name, veg: i.veg, variant: v ? v.name : '', addOns: ad.map(a => a.name), note: note || '', unit: base + add, qty };
  }
  const simpleSig = i => makeLine(i, null, [], '', 1).sig; // same sig quickAdd stores
  function quickAdd(i) { const sig = simpleSig(i); const l = st.cart.find(x => x.sig === sig); if (l) l.qty++; else st.cart.push(makeLine(i, null, [], '', 1)); changed(); haptic(); }
  function quickDec(i) { const sig = simpleSig(i); const idx = st.cart.findIndex(x => x.sig === sig); if (idx > -1) { st.cart[idx].qty--; if (st.cart[idx].qty <= 0) st.cart.splice(idx, 1); } changed(); haptic(); }
  function changed() { save(); renderPopular(); renderMenu(); cartbar(); if ($('#s-cart').classList.contains('active')) renderCart(); }
  const count = () => st.cart.reduce((s, l) => s + l.qty, 0);
  const subtotal = () => st.cart.reduce((s, l) => s + l.unit * l.qty, 0);

  function cartbar() {
    const n = count(), d = $('#cart-dot');
    if (n) { d.textContent = n; d.classList.remove('hide'); } else d.classList.add('hide');
    $('#cb-count').textContent = n + (n === 1 ? ' item' : ' items'); $('#cb-total').textContent = money(subtotal());
    const bar = $('#cartbar'); const onShop = $('#s-menu').classList.contains('active') || $('#s-home').classList.contains('active'); (n > 0 && onShop) ? bar.classList.add('show') : bar.classList.remove('show');
  }

  /* ---------- item sheet ---------- */
  function openSheet(i) {
    if (i.soldOut) return;
    if (!hasOpts(i)) { quickAdd(i); toast(i.name + ' added', '✓'); return; }
    st.sheetItem = i; st.sheetSel = { variant: i.variants && i.variants.length ? i.variants[0] : null, addOns: [], note: '', qty: 1 };
    renderSheet(); $('#scrim').classList.add('show'); $('#sheet').classList.add('show');
  }
  function closeSheet() { $('#scrim').classList.remove('show'); $('#sheet').classList.remove('show'); st.sheetItem = null; }
  function escH(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
  async function openBill() {
    $('#sheet-body').innerHTML = '<div style="padding:30px 0;text-align:center;color:var(--ink2)">Loading your bill…</div>';
    $('#sheet-foot').innerHTML = '';
    $('#scrim').classList.add('show'); $('#sheet').classList.add('show'); st.sheetItem = null;
    let b; try { b = await window.API.getBill(); } catch (e) { b = null; }
    if (!b || !b.ok) { $('#sheet-body').innerHTML = '<div style="padding:26px 16px;text-align:center;color:var(--ink2)">Couldn’t load the bill. Please try again.</div>'; $('#sheet-foot').innerHTML = ''; return; }
    if (b.empty) { $('#sheet-body').innerHTML = '<div style="padding:26px 16px 30px;text-align:center"><div style="font-size:34px">🧾</div><div style="margin-top:8px;font-weight:700;font-size:16px">No running bill yet</div><div style="color:var(--ink2);margin-top:4px">Place an order and it will show up here.</div></div>'; $('#sheet-foot').innerHTML = ''; return; }
    const rows = b.items.map(it => '<div style="display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px dashed var(--hair)"><span style="flex:1;min-width:0">' + escH(it.item_name) + (it.qty > 1 ? ' <span style="color:var(--ink2)">× ' + it.qty + '</span>' : '') + '</span><span style="font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap">' + money(it.amount) + '</span></div>').join('');
    $('#sheet-body').innerHTML =
      '<div style="padding:4px 18px 2px">' +
      '<div style="display:flex;justify-content:space-between;align-items:baseline;margin:2px 0 10px"><b style="font-size:18px">Your bill</b><span style="color:var(--ink2);font-size:13px">' + escH(b.table) + '</span></div>' +
      rows +
      '<div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:13px"><b style="font-size:17px">Total</b><b style="font-size:20px;color:var(--brand)">' + money(b.total) + '</b></div>' +
      '<div style="color:var(--ink2);font-size:12.5px;margin-top:10px;line-height:1.45">Pay with any UPI app below. Staff will confirm your payment.</div>' +
      '</div>';
    if (b.upi_id) {
      const q = 'pa=' + encodeURIComponent(b.upi_id) + '&am=' + Number(b.total || 0).toFixed(2) + '&cu=INR&pn=' + encodeURIComponent(b.shop_name || 'Shop') + '&tn=' + encodeURIComponent('Bill ' + (b.bill_no || ''));
      const bs = 'display:block;width:100%;box-sizing:border-box;text-align:center;padding:14px;border-radius:12px;font-weight:700;font-size:15px;text-decoration:none;';
      $('#sheet-foot').innerHTML =
        '<div style="width:100%;display:flex;flex-direction:column;gap:10px">' +
        '<a style="' + bs + 'background:#5F259F;color:#fff" href="phonepe://pay?' + q + '">Pay by PhonePe</a>' +
        '<a style="' + bs + 'background:#2D7FF9;color:#fff" href="tez://upi/pay?' + q + '">Pay by Google Pay</a>' +
        '<a style="' + bs + 'background:#012B72;color:#fff" href="paytmmp://pay?' + q + '">Pay by Paytm</a>' +
        '<a style="' + bs + 'background:#fff;color:#111;border:1.5px solid var(--hair)" href="upi://pay?' + q + '">Pay by any UPI app</a>' +
        '</div>';
    } else {
      $('#sheet-foot').innerHTML = '<div style="width:100%;color:var(--ink2);font-size:13px;text-align:center;padding:4px">Please pay at the counter.</div>';
    }
  }
  window.openBill = openBill;
  function sUnit() { const i = st.sheetItem, s = st.sheetSel; return (s.variant ? s.variant.price : i.price) + s.addOns.reduce((a, x) => a + x.price, 0); }
  function renderSheet() {
    const i = st.sheetItem, s = st.sheetSel; let b = '';
    b += photo(i, 'd-img') + '<div class="d-body"><h2><span class="' + (i.veg ? 'veg' : 'nonveg') + '"></span>' + i.name + '</h2>' + (dupeName(i) ? '' : '<div class="each">' + i.desc + '</div>') + '</div>';
    if (i.variants && i.variants.length) { b += '<div class="og"><div class="gt">Choose <span class="req">Required</span></div>'; i.variants.forEach((v, x) => { b += '<div class="opt" data-v="' + x + '"><span class="radio ' + (s.variant && s.variant.name === v.name ? 'on' : '') + '"></span><span class="lb">' + v.name + '</span><span class="op">' + money(v.price) + '</span></div>'; }); b += '</div>'; }
    if (i.addOns && i.addOns.length) { b += '<div class="og"><div class="gt">Add-ons</div>'; i.addOns.forEach((a, x) => { const on = s.addOns.some(y => y.name === a.name); b += '<div class="opt" data-a="' + x + '"><span class="chk ' + (on ? 'on' : '') + '">' + (on ? '✓' : '') + '</span><span class="lb">' + a.name + '</span><span class="op">+' + money(a.price) + '</span></div>'; }); b += '</div>'; }
    b += '<div class="og"><textarea id="s-note" placeholder="Special instructions… e.g. less spicy" style="width:100%;border:1px solid var(--hair);border-radius:12px;padding:11px;font-size:13px;resize:none;min-height:54px;background:var(--panel)">' + (s.note || '') + '</textarea></div>';
    $('#sheet-body').innerHTML = b;
    $('#sheet-foot').innerHTML = '<div class="stepper"><button data-sq="-1">−</button><span class="q">' + s.qty + '</span><button data-sq="1">+</button></div><button class="btn" id="s-add">Add · ' + money(sUnit() * s.qty) + '</button>';
  }
  function sheetAdd() {
    const i = st.sheetItem, s = st.sheetSel, ne = $('#s-note'); if (ne) s.note = ne.value.trim();
    const l = makeLine(i, s.variant, s.addOns, s.note, s.qty), e = st.cart.find(x => x.sig === l.sig);
    if (e) e.qty += s.qty; else st.cart.push(l);
    changed(); closeSheet(); toast(i.name + ' added', '✓'); haptic(12);
  }

  /* ---------- cart screen ---------- */
  function renderCart() {
    const body = $('#cart-body');
    if (!st.cart.length) { body.innerHTML = empty('🛒', 'Your cart is empty', 'Add some dishes to get started.') + '<div class="px"><button class="btn" id="browse">Browse menu</button></div>'; $('#browse').onclick = () => show('s-menu'); removeBar(); return; }
    $('#c-sub').textContent = R.tableLabel + ' · ' + count() + ' items';
    const sub = subtotal(), tax = Math.round(sub * 0.05), total = sub + tax;
    let h = '';
    st.cart.forEach((l, idx) => {
      const opt = [l.variant, l.addOns.join(', ')].filter(Boolean).join(' · ');
      const hasNote = !!(l.note && l.note.length);
      const open = l._noteOpen || hasNote; // show the field only when opened or already noted
      h += '<div class="cart-item">' +
        '<div class="ci-main">' +
          '<div class="info"><div class="nm"><span class="' + (l.veg ? 'veg' : 'nonveg') + '"></span>' + l.name + '</div>' +
          '<div class="each">' + money(l.unit) + ' each</div>' + (opt ? '<div class="opt">' + opt + '</div>' : '') +
          (open ? '' : '<button class="note-toggle" data-noteicon="' + idx + '">📝 Add note</button>') +
          '</div>' +
          '<div class="rt"><div class="step"><button data-cdec="' + idx + '">−</button><span class="q">' + l.qty + '</span><button data-cinc="' + idx + '">+</button></div><div class="price">' + money(l.unit * l.qty) + '</div></div>' +
        '</div>' +
        (open ? '<div class="ci-note-input"><span class="pen">📝</span><input data-note="' + idx + '" placeholder="Add a note — e.g. extra jam, extra nuts" value="' + esc(l.note) + '"><button class="note-x" data-noteclose="' + idx + '">✕</button></div>' : '') +
      '</div>';
    });
    h += '<div class="addmore" id="addmore">＋ Add more items</div>';
    h += '<div class="kitchen-note"><div class="l">Note for the kitchen <span class="muted" style="font-weight:400">(optional)</span></div><textarea id="korder" placeholder="e.g. less sugar">' + (st.kitchenNote || '') + '</textarea></div>';
    h += '<div class="total-row"><span>Total</span><span>' + money(total) + '</span></div>';
    h += '<div class="paynote">Pay at the counter or to the waiter after your meal. Nothing is charged now.</div>';
    body.innerHTML = h;
    $('#addmore').onclick = () => show('s-menu');
    $('#korder').addEventListener('input', e => st.kitchenNote = e.target.value);
    // per-item notes (e.g. "extra jam") — update live without re-rendering
    $$('#cart-body [data-note]').forEach((inp) => {
      inp.addEventListener('input', (e) => { const i = +inp.dataset.note; if (st.cart[i]) st.cart[i].note = e.target.value; });
    });
    // 📝 icon reveals the note field for that item
    $$('#cart-body [data-noteicon]').forEach((b) => {
      b.onclick = () => { const i = +b.dataset.noteicon; if (st.cart[i]) st.cart[i]._noteOpen = true; st._focusNote = i; renderCart(); };
    });
    // ✕ closes + clears the note field
    $$('#cart-body [data-noteclose]').forEach((b) => {
      b.onclick = () => { const i = +b.dataset.noteclose; if (st.cart[i]) { st.cart[i].note = ''; st.cart[i]._noteOpen = false; } renderCart(); };
    });
    if (st._focusNote != null) { const el = $('#cart-body [data-note="' + st._focusNote + '"]'); if (el) el.focus(); st._focusNote = null; }
    removeBar();
    const bar = document.createElement('div'); bar.className = 'order-bar'; bar.id = 'order-bar';
    bar.innerHTML = '<button class="btn" id="place">Place order · ' + money(total) + '</button>';
    $('#s-cart').appendChild(bar); $('#place').onclick = placeOrder;
  }
  function removeBar() { const b = $('#order-bar'); if (b) b.remove(); }

  async function placeOrder() {
    const btn = $('#place'); if (btn) { btn.disabled = true; btn.textContent = 'Placing your order…'; }
    const sub = subtotal(), total = sub + Math.round(sub * 0.05);
    const items = st.cart.map(l => ({ id: l.itemId, name: l.name, qty: l.qty, variant: l.variant, addOns: l.addOns, note: [l.note, st.kitchenNote].filter(Boolean).join(' · ') }));
    try {
      const res = await window.API.placeOrder({ items, total });
      if (res && res.ok) { st.cart = []; st.kitchenNote = ''; save(); removeBar(); showStatus(res); startPoll(); haptic(20); }
      else throw new Error('failed');
    } catch (e) { toast('Could not place order. Try again.', '⚠️'); if (btn) { btn.disabled = false; btn.textContent = 'Place order'; } }
  }

  /* ---------- status screen ---------- */
  const STEPS = [
    { k: 'placed', t: 'Received', done: 'Done', now: 'Received' },
    { k: 'preparing', t: 'Preparing', done: 'Done', now: 'Now' },
    { k: 'ready', t: 'Ready', done: 'Done', now: 'Almost there', sub: 'We bring it to your table' },
    { k: 'served', t: 'Served', done: 'Enjoy', now: 'Enjoy', sub: 'Enjoy your meal' }
  ];
  function showStatus(res) { renderStatus({ status: res.pending ? 'pending' : 'placed', orderId: res.orderId, eta: res.etaMins, items: null, total: res.grandTotal }); show('s-status'); }
  // Per-dish status chip + the ordered-items list shown on the status screen, so
  // the guest sees WHAT they ordered and tracks each dish (Queued / Preparing /
  // Ready / Served). The per-dish data (o.items[].status) was already fetched on
  // every poll but was previously collapsed to just an "N items" count.
  function dishChip(s) {
    const m = { queue: ['Queued', 'q'], prep: ['Preparing', 'p'], ready: ['Ready', 'r'], served: ['Served', 's'] }[s] || ['Queued', 'q'];
    return '<span class="dchip dchip-' + m[1] + '">' + m[0] + '</span>';
  }
  function orderItemsHtml(items) {
    if (!items || !items.length) return '';
    return '<div class="st-items"><div class="st-items-h">Your order</div>' +
      items.map(function (it) {
        return '<div class="st-irow"><span class="st-iqty">' + (it.qty || 1) + '×</span>' +
          '<span class="st-iname">' + esc(it.name) + '</span>' + dishChip(it.status) + '</div>';
      }).join('') + '</div>';
  }
  function renderStatus(o) {
    // Staff-Approval mode: order is placed but a waiter/owner must Accept it
    // before the kitchen gets it. Show a clear "waiting" screen; it flips to the
    // normal step flow once accepted, or to a "not accepted" screen if rejected.
    if (o.status === 'pending') { renderPending(o); return; }
    if (o.status === 'rejected') { renderRejected(o); return; }
    const idx = STEPS.findIndex(s => s.k === o.status);
    let steps = '<div class="vstep">';
    STEPS.forEach((s, i) => {
      const cls = i < idx ? 'done' : (i === idx ? 'now' : '');
      const sub = i < idx ? s.done : (i === idx ? s.now : (s.sub || ''));
      steps += '<div class="s ' + cls + '"><div class="dot">' + (i < idx ? '✓' : (i + 1)) + '</div><div class="tx"><div class="t">' + s.t + '</div>' + (sub ? '<div class="sub">' + sub + '</div>' : '') + '</div></div>';
    });
    steps += '</div>';
    const nItems = o.items ? o.items.reduce((s, it) => s + (it.qty || 0), 0) : count();
    const totTxt = o.total ? money(o.total) + ', pay after your meal' : 'Pay after your meal';
    $('#s-status').innerHTML =
      '<div class="st-top"><div class="brandmark"><div class="logo">' + R.logoText + '</div><div class="name">' + R.restaurantName + '</div></div><div class="tbadge">' + R.tableLabel + '</div></div>' +
      '<div class="st-head"><div class="st-check">✓</div><h1>Order placed</h1><div class="eta">' + (o.status === 'served' ? 'Enjoy your meal 😋' : o.status === 'ready' ? 'Your food is ready!' : 'Ready in about ' + (o.eta || 15) + ' min') + '</div></div>' +
      steps +
      orderItemsHtml(o.items) +
      '<div class="st-sum"><span>' + (nItems ? nItems + ' items' : 'Your order') + '</span><span>' + totTxt + '</span></div>' +
      '<div class="st-actions"><button class="btn" id="st-viewbill" style="background:var(--brand);color:#fff">💳 View bill & pay</button><button class="btn ghost" id="st-add">＋ Add more items</button><div class="st-split"><button class="btn soft" id="st-bill">🧾 Request bill</button><button class="btn soft" id="st-waiter">🔔 Call waiter</button></div></div>';
    const vb = $('#st-viewbill'); if (vb) vb.onclick = openBill;
    const a = $('#st-add'); if (a) a.onclick = () => { stopPoll(); show('s-menu'); };
    const b = $('#st-bill'); if (b) b.onclick = () => service('bill');
    const w = $('#st-waiter'); if (w) w.onclick = () => service('waiter');
  }
  // Waiting for a waiter/owner to Accept (Staff-Approval mode).
  function renderPending(o) {
    const nItems = o.items ? o.items.reduce((s, it) => s + (it.qty || 0), 0) : count();
    const totTxt = o.total ? money(o.total) + ', pay after your meal' : 'Pay after your meal';
    $('#s-status').innerHTML =
      '<div class="st-top"><div class="brandmark"><div class="logo">' + R.logoText + '</div><div class="name">' + R.restaurantName + '</div></div><div class="tbadge">' + R.tableLabel + '</div></div>' +
      '<div class="st-head"><div class="st-check" style="background:#F2A72E">⏳</div><h1>Sent to staff</h1><div class="eta">Waiting for the staff to accept your order…</div></div>' +
      orderItemsHtml(o.items) +
      '<div class="st-sum"><span>' + (nItems ? nItems + ' items' : 'Your order') + '</span><span>' + totTxt + '</span></div>' +
      '<div class="st-actions"><div class="st-split"><button class="btn soft" id="st-waiter">🔔 Call waiter</button></div></div>';
    const w = $('#st-waiter'); if (w) w.onclick = () => service('waiter');
  }
  // The order was declined (or cancelled) by staff.
  function renderRejected(o) {
    $('#s-status').innerHTML =
      '<div class="st-top"><div class="brandmark"><div class="logo">' + R.logoText + '</div><div class="name">' + R.restaurantName + '</div></div><div class="tbadge">' + R.tableLabel + '</div></div>' +
      '<div class="st-head"><div class="st-check" style="background:#F04438">!</div><h1>Order not accepted</h1><div class="eta">Sorry, the staff couldn\'t take this order. Please call a waiter or try again.</div></div>' +
      '<div class="st-actions"><button class="btn ghost" id="st-add">← Back to menu</button><div class="st-split"><button class="btn soft" id="st-waiter">🔔 Call waiter</button></div></div>';
    const a = $('#st-add'); if (a) a.onclick = () => { stopPoll(); show('s-menu'); };
    const w = $('#st-waiter'); if (w) w.onclick = () => service('waiter');
  }
  function startPoll() {
    stopPoll();
    const tick = async () => { const o = await window.API.getOrderStatus(); if (o && $('#s-status').classList.contains('active')) { renderStatus({ status: o.status, orderId: o.id, eta: 15, items: o.items, total: o.total }); if (o.status === 'served' || o.status === 'rejected') stopPoll(); } };
    st.timer = setInterval(tick, 4000); setTimeout(tick, 1200);
  }
  function stopPoll() { if (st.timer) { clearInterval(st.timer); st.timer = null; } }

  /* ---------- services ---------- */
  // waiter / bill / water are TOGGLES (tap = request + turn green, tap = cancel).
  const SVC = {
    waiter: { on: 'Waiter is coming', onSub: 'Tap again to cancel', off: 'Call waiter', offSub: "We'll come over", ask: 'A waiter is on the way 🔔' },
    bill:   { on: 'Bill requested',   onSub: 'Tap to cancel',       off: 'Request bill', offSub: 'We bring it to you', ask: "Bill requested — we'll bring it 🧾" },
    water:  { on: 'Water requested',  onSub: 'Tap to cancel',       off: 'Water',        offSub: 'Ask for a refill',  ask: 'Water is on the way 💧' }
  };
  async function service(type) {
    if (type === 'wifi') { toast('Wi-Fi: Bit2Shop-Guest · pass: welcome123 📶', '📶'); haptic(); return; }
    const c = SVC[type];
    if (!c) { toast('Request sent', '✓'); try { await window.API.requestService(type); } catch (e) {} return; }
    st.svcOn[type] = !st.svcOn[type];
    const tile = document.querySelector('.need[data-service="' + type + '"]');
    if (tile) {
      const l = tile.querySelector('.l'), d = tile.querySelector('.d');
      tile.classList.toggle('active', st.svcOn[type]);
      if (l) l.textContent = st.svcOn[type] ? c.on : c.off;
      if (d) d.textContent = st.svcOn[type] ? c.onSub : c.offSub;
    }
    toast(st.svcOn[type] ? c.ask : 'Cancelled', '✓');
    haptic();
    try { await window.API.requestService(st.svcOn[type] ? type : type + '_cancel'); } catch (e) {}
  }

  /* ---------- events ---------- */
  function bind() {
    $('#btn-view-menu').onclick = () => show('s-menu');
    $('#m-back').onclick = () => show('s-home');
    $('#c-back').onclick = () => show('s-menu');
    $('#m-cart').onclick = () => { renderCart(); show('s-cart'); };
    $('#cartbar-inner').onclick = () => { renderCart(); show('s-cart'); };
    $('#scrim').onclick = closeSheet;
    $('#pop-seeall').onclick = () => show('s-menu');
    $$('.need').forEach(n => n.onclick = () => { if (n.dataset.action === 'viewbill') openBill(); else service(n.dataset.service); });
    $('#veg-sw').onclick = function () { st.vegOnly = !st.vegOnly; this.classList.toggle('on', st.vegOnly); renderMenu(); };
    $('#tabs').addEventListener('click', e => { const t = e.target.closest('.tab'); if (!t) return; st.course = t.dataset.course; st.search = ''; $('#search').value = ''; renderTabs(); renderMenu(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
    $('#search').addEventListener('input', e => { st.search = e.target.value.trim(); renderMenu(); });
    $('#pop-scroll').addEventListener('click', e => {
      const inc = e.target.closest('[data-inc]'); if (inc) { e.stopPropagation(); quickAdd(find(inc.dataset.inc)); return; }
      const dec = e.target.closest('[data-dec]'); if (dec) { e.stopPropagation(); quickDec(find(dec.dataset.dec)); return; }
      const op = e.target.closest('[data-open]'); if (op) { e.stopPropagation(); openSheet(find(op.dataset.open)); return; }
      const p = e.target.closest('[data-pop]'); if (p) { const i = find(p.dataset.pop); if (hasOpts(i)) openSheet(i); else { quickAdd(i); toast(i.name + ' added', '✓'); } }
    });
    $('#menu-list').addEventListener('click', e => {
      const inc = e.target.closest('[data-inc]'); if (inc) { e.stopPropagation(); quickAdd(find(inc.dataset.inc)); return; }
      const dec = e.target.closest('[data-dec]'); if (dec) { e.stopPropagation(); quickDec(find(dec.dataset.dec)); return; }
      const it = e.target.closest('[data-item]'); if (it) { e.stopPropagation(); openSheet(find(it.dataset.item)); return; }
      const op = e.target.closest('[data-open]'); if (op) openSheet(find(op.dataset.open));
    });
    $('#sheet-body').addEventListener('click', e => {
      const v = e.target.closest('[data-v]'); if (v) { st.sheetSel.variant = st.sheetItem.variants[+v.dataset.v]; renderSheet(); return; }
      const a = e.target.closest('[data-a]'); if (a) { const ad = st.sheetItem.addOns[+a.dataset.a], i = st.sheetSel.addOns.findIndex(x => x.name === ad.name); if (i > -1) st.sheetSel.addOns.splice(i, 1); else st.sheetSel.addOns.push(ad); renderSheet(); }
    });
    $('#sheet-foot').addEventListener('click', e => { const sq = e.target.closest('[data-sq]'); if (sq) { st.sheetSel.qty = Math.max(1, st.sheetSel.qty + (+sq.dataset.sq)); renderSheet(); return; } if (e.target.closest('#s-add')) sheetAdd(); });
    $('#cart-body').addEventListener('click', e => {
      const inc = e.target.closest('[data-cinc]'); if (inc) { st.cart[+inc.dataset.cinc].qty++; changed(); haptic(); return; }
      const dec = e.target.closest('[data-cdec]'); if (dec) { const i = +dec.dataset.cdec; st.cart[i].qty--; if (st.cart[i].qty <= 0) st.cart.splice(i, 1); changed(); haptic(); }
    });
  }

  function boot() { initBrand(); bind(); loadMenu(); cartbar(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
