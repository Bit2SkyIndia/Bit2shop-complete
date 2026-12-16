/* =========================================================================
   config.js — per-restaurant config + QR token handling
   -------------------------------------------------------------------------
   The QR on each table opens:  index.html?t=<token>
   In production the token is an OPAQUE code; the backend "bridge" resolves it
   to  Restaurant -> Branch -> Table  and returns that restaurant's brand +
   menu. Here we read the token from the URL and (for the demo) map a few
   sample tokens to sample restaurants so you can preview multi-restaurant
   theming. Swap RESTAURANTS[...] for a real bridge call in api.js later.
   ========================================================================= */
(function () {
  'use strict';

  // --- read the table token from the QR url (?t=...) ---
  const params = new URLSearchParams(location.search);
  const token = params.get('t') || 'demo-jannah-05';

  // --- LIVE vs DEMO --------------------------------------------------------
  // Opened as a local file  -> DEMO (uses the sample data below).
  // Served from the backend -> LIVE (talks to the real bridge, same origin).
  // Force demo while on a server with ?demo=1.
  const LIVE = (location.protocol === 'http:' || location.protocol === 'https:')
            && params.get('demo') !== '1';
  const backendBase = LIVE ? location.origin : null;

  // --- DEMO restaurant directory (replace with a bridge lookup in prod) ---
  // Each entry = one restaurant/branch brand the token can resolve to.
  const RESTAURANTS = {
    'demo-jannah-05': {
      token: 'demo-jannah-05',
      restaurantName: 'Jannah Burger',
      branchName: 'MG Road',
      tableLabel: 'Table 05',
      tagline: 'Smash, grill, repeat',
      heroEmoji: '🍔',
      logoText: 'J',
      currency: '₹',
      // brand colours (CSS vars overridden at runtime)
      brand: '#F2683C', brand2: '#FF8A5B', brandPress: '#D9521F', brandSoft: '#FCE9DF',
      orderingOpen: true,        // bridge tells us if POS day-session is open
      upiId: 'jannahburger@okicici',
      googleReviewUrl: 'https://search.google.com/local/writereview?placeid=DEMO',
      menuKey: 'jannah'
    },
    'demo-meistani-01': {
      token: 'demo-meistani-01',
      restaurantName: 'Meistani IChai',
      branchName: 'Main',
      tableLabel: 'Table 01',
      tagline: 'Chai, snacks & good vibes',
      heroEmoji: '☕',
      logoText: 'M',
      currency: '₹',
      // warm coffee-brown + cream — matches the EasyPOS app branding
      brand: '#8A5524', brand2: '#A9743A', brandPress: '#6E4019', brandSoft: '#F1E4D6',
      orderingOpen: true,
      upiId: 'meistaniichai@okicici',
      googleReviewUrl: 'https://search.google.com/local/writereview?placeid=DEMO',
      menuKey: 'meistani'
    },
    'demo-greenleaf-12': {
      token: 'demo-greenleaf-12',
      restaurantName: 'Green Leaf Cafe',
      branchName: 'Baner',
      tableLabel: 'Table 12',
      tagline: 'Fresh & pure veg',
      heroEmoji: '🥗',
      logoText: 'G',
      currency: '₹',
      brand: '#2FA86A', brand2: '#4FC98A', brandPress: '#1F7D4C', brandSoft: '#E4F6EC',
      orderingOpen: true,
      upiId: 'greenleaf@okaxis',
      googleReviewUrl: 'https://search.google.com/local/writereview?placeid=DEMO',
      menuKey: 'greenleaf'
    }
  };

  // In LIVE mode the real brand/menu come from the bridge (get_web_menu).
  // Start with a neutral placeholder; app.js fills it in after the menu loads.
  const LIVE_PLACEHOLDER = {
    token: token, restaurantName: 'Loading…', branchName: '', tableLabel: '',
    tagline: 'Order from your table', heroEmoji: '🍽️', logoText: '•', currency: '₹',
    brand: '#F2683C', brand2: '#FF8A5B', brandPress: '#D9521F', brandSoft: '#FCE9DF',
    orderingOpen: true, upiId: '', googleReviewUrl: '', menuKey: null, live: true
  };

  const restaurant = LIVE
    ? LIVE_PLACEHOLDER
    : (RESTAURANTS[token] || RESTAURANTS['demo-jannah-05']);

  // --- apply restaurant brand colours to CSS variables ---
  function applyTheme(r) {
    const root = document.documentElement.style;
    root.setProperty('--brand', r.brand);
    root.setProperty('--brand-2', r.brand2);
    root.setProperty('--brand-press', r.brandPress);
    root.setProperty('--brand-soft', r.brandSoft);
    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) themeMeta.setAttribute('content', r.brand);
  }
  applyTheme(restaurant);

  window.APP_CONFIG = {
    token: token,
    live: LIVE,
    backendBase: backendBase,
    restaurant: restaurant,
    allRestaurants: RESTAURANTS,
    applyTheme: applyTheme
  };
})();
