/* =========================================================================
   menu-data.js — DEMO menu (stand-in for the bridge's get_web_menu response)
   -------------------------------------------------------------------------
   Shape mirrors what the real bridge should return per item:
     { id, name, desc, price, course, veg, soldOut, tagline, emoji,
       variants:[{name,price}], addOns:[{name,price}] }
   Prices are the canonical price; in production the SERVER recomputes the
   final amount + GST (never trust the client). See api.js placeOrder().
   ========================================================================= */
(function () {
  'use strict';

  const JANNAH = {
    courses: ['Bestsellers', 'Burgers', 'Sides', 'Shakes', 'Desserts'],
    items: [
      { id: 'B01', name: 'Smash Burger', desc: 'Beef patty, cheddar, pickles & house sauce', price: 890, course: 'Bestsellers', veg: false, soldOut: false, tagline: '★ Most loved', emoji: '🍔',
        variants: [{ name: 'Single', price: 890 }, { name: 'Double', price: 1190 }],
        addOns: [{ name: 'Extra cheese', price: 60 }, { name: 'Jalapeños', price: 40 }, { name: 'Bacon', price: 120 }] },
      { id: 'B02', name: 'Crispy Chicken Burger', desc: 'Buttermilk-fried chicken, slaw, chipotle mayo', price: 320, course: 'Bestsellers', veg: false, soldOut: false, tagline: '', emoji: '🍗',
        variants: [], addOns: [{ name: 'Extra patty', price: 110 }, { name: 'Cheese slice', price: 40 }] },
      { id: 'B03', name: 'Paneer Zinger', desc: 'Spiced crispy paneer, mint slaw, soft bun', price: 260, course: 'Burgers', veg: true, soldOut: false, tagline: '', emoji: '🧀',
        variants: [], addOns: [{ name: 'Extra cheese', price: 50 }] },
      { id: 'B04', name: 'Classic Veg Burger', desc: 'Potato-corn patty, lettuce, tomato', price: 150, course: 'Burgers', veg: true, soldOut: false, tagline: '', emoji: '🍔', variants: [], addOns: [] },
      { id: 'S01', name: 'Peri Peri Fries', desc: 'Crispy fries tossed in peri peri', price: 140, course: 'Sides', veg: true, soldOut: false, tagline: '', emoji: '🍟',
        variants: [{ name: 'Regular', price: 140 }, { name: 'Large', price: 200 }], addOns: [{ name: 'Cheese dip', price: 50 }] },
      { id: 'S02', name: 'Loaded Nachos', desc: 'Corn chips, cheese sauce, salsa, jalapeños', price: 220, course: 'Sides', veg: true, soldOut: true, tagline: '', emoji: '🌮', variants: [], addOns: [] },
      { id: 'S03', name: 'Chicken Wings (6)', desc: 'Smoky barbecue glaze', price: 280, course: 'Sides', veg: false, soldOut: false, tagline: '', emoji: '🍗', variants: [], addOns: [{ name: 'Extra dip', price: 40 }] },
      { id: 'K01', name: 'Oreo Thick Shake', desc: 'Creamy vanilla shake, crushed Oreo', price: 180, course: 'Shakes', veg: true, soldOut: false, tagline: '', emoji: '🥤', variants: [], addOns: [] },
      { id: 'K02', name: 'Belgian Choco Shake', desc: 'Rich dark chocolate, whipped cream', price: 210, course: 'Shakes', veg: true, soldOut: false, tagline: '', emoji: '🍫', variants: [], addOns: [] },
      { id: 'D01', name: 'Molten Lava Cake', desc: 'Warm gooey chocolate centre', price: 160, course: 'Desserts', veg: true, soldOut: false, tagline: '', emoji: '🍰', variants: [], addOns: [{ name: 'Vanilla scoop', price: 60 }] }
    ]
  };

  const GREENLEAF = {
    courses: ['Bestsellers', 'Starters', 'Mains', 'Breads', 'Drinks'],
    items: [
      { id: 'G01', name: 'Paneer Tikka', desc: 'Char-grilled cottage cheese, 6 pcs', price: 260, course: 'Bestsellers', veg: true, soldOut: false, tagline: '★ Chef special', emoji: '🧆',
        variants: [{ name: 'Half', price: 260 }, { name: 'Full', price: 420 }], addOns: [{ name: 'Extra chutney', price: 20 }] },
      { id: 'G02', name: 'Veg Hariyali Kebab', desc: 'Spinach & herb patties, 4 pcs', price: 220, course: 'Starters', veg: true, soldOut: false, tagline: '', emoji: '🥬', variants: [], addOns: [] },
      { id: 'G03', name: 'Dal Makhani', desc: 'Slow-cooked black lentils, butter, cream', price: 240, course: 'Mains', veg: true, soldOut: false, tagline: '★ Bestseller', emoji: '🍲',
        variants: [{ name: 'Half', price: 240 }, { name: 'Full', price: 360 }], addOns: [] },
      { id: 'G04', name: 'Paneer Butter Masala', desc: 'Creamy tomato gravy, soft paneer', price: 290, course: 'Mains', veg: true, soldOut: false, tagline: '', emoji: '🍛',
        variants: [{ name: 'Half', price: 290 }, { name: 'Full', price: 450 }], addOns: [] },
      { id: 'G05', name: 'Veg Biryani', desc: 'Fragrant basmati, garden vegetables, raita', price: 220, course: 'Mains', veg: true, soldOut: false, tagline: '', emoji: '🍚', variants: [], addOns: [{ name: 'Extra raita', price: 30 }] },
      { id: 'G06', name: 'Butter Naan', desc: 'Soft tandoori bread, brushed with butter', price: 50, course: 'Breads', veg: true, soldOut: false, tagline: '', emoji: '🫓', variants: [], addOns: [] },
      { id: 'G07', name: 'Garlic Naan', desc: 'Tandoori bread, fresh garlic & coriander', price: 70, course: 'Breads', veg: true, soldOut: false, tagline: '', emoji: '🧄', variants: [], addOns: [] },
      { id: 'G08', name: 'Masala Chaas', desc: 'Spiced buttermilk, roasted cumin', price: 60, course: 'Drinks', veg: true, soldOut: false, tagline: '', emoji: '🥛', variants: [], addOns: [] },
      { id: 'G09', name: 'Fresh Lime Soda', desc: 'Sweet / salted', price: 80, course: 'Drinks', veg: true, soldOut: false, tagline: '', emoji: '🍋',
        variants: [{ name: 'Sweet', price: 80 }, { name: 'Salted', price: 80 }], addOns: [] }
    ]
  };

  const MEISTANI = {
    courses: ['Bestsellers', 'Chai', 'Coffee', 'Snacks', 'Sandwiches', 'Desserts'],
    items: [
      { id: 'M01', name: 'Masala Chai', desc: 'Classic cutting chai with secret masala', price: 20, course: 'Bestsellers', veg: true, soldOut: false, tagline: '★ Most loved', emoji: '☕',
        variants: [{ name: 'Cutting', price: 20 }, { name: 'Full', price: 35 }], addOns: [{ name: 'Extra elaichi', price: 5 }] },
      { id: 'M02', name: 'Adrak (Ginger) Chai', desc: 'Strong, warming, fresh ginger', price: 25, course: 'Chai', veg: true, soldOut: false, tagline: '', emoji: '🫚',
        variants: [{ name: 'Cutting', price: 25 }, { name: 'Full', price: 40 }], addOns: [] },
      { id: 'M03', name: 'Elaichi Chai', desc: 'Fragrant cardamom milk tea', price: 25, course: 'Chai', veg: true, soldOut: false, tagline: '', emoji: '☕',
        variants: [{ name: 'Cutting', price: 25 }, { name: 'Full', price: 40 }], addOns: [] },
      { id: 'M04', name: 'Kesar Malai Chai', desc: 'Saffron & cream — rich and special', price: 50, course: 'Chai', veg: true, soldOut: false, tagline: '★ Special', emoji: '🌼', variants: [], addOns: [] },
      { id: 'M05', name: 'Filter Coffee', desc: 'South-Indian degree coffee', price: 40, course: 'Coffee', veg: true, soldOut: false, tagline: '', emoji: '☕', variants: [], addOns: [] },
      { id: 'M06', name: 'Cold Coffee', desc: 'Thick, creamy, chilled', price: 90, course: 'Coffee', veg: true, soldOut: false, tagline: '', emoji: '🧋',
        variants: [], addOns: [{ name: 'Ice cream scoop', price: 30 }, { name: 'Chocolate', price: 20 }] },
      { id: 'M07', name: 'Vada Pav', desc: 'Mumbai classic, dry garlic chutney', price: 25, course: 'Bestsellers', veg: true, soldOut: false, tagline: '★ Bestseller', emoji: '🍔',
        variants: [], addOns: [{ name: 'Extra chutney', price: 5 }, { name: 'Fried chilli', price: 5 }] },
      { id: 'M08', name: 'Samosa (2 pcs)', desc: 'Crispy, spiced potato filling', price: 30, course: 'Snacks', veg: true, soldOut: false, tagline: '', emoji: '🥟', variants: [], addOns: [] },
      { id: 'M09', name: 'Poha', desc: 'Light flattened rice, lemon & sev', price: 40, course: 'Snacks', veg: true, soldOut: false, tagline: '', emoji: '🍚', variants: [], addOns: [] },
      { id: 'M10', name: 'Masala Maggi', desc: 'Hot buttery masala noodles', price: 60, course: 'Snacks', veg: true, soldOut: false, tagline: '', emoji: '🍜',
        variants: [{ name: 'Plain', price: 50 }, { name: 'Masala', price: 60 }, { name: 'Cheese', price: 80 }], addOns: [] },
      { id: 'M11', name: 'Grilled Veg Sandwich', desc: 'Veggies, chutney, melted cheese', price: 80, course: 'Sandwiches', veg: true, soldOut: false, tagline: '', emoji: '🥪',
        variants: [], addOns: [{ name: 'Extra cheese', price: 20 }] },
      { id: 'M12', name: 'Bun Maska', desc: 'Soft bun, loads of butter', price: 35, course: 'Sandwiches', veg: true, soldOut: false, tagline: '', emoji: '🧈', variants: [], addOns: [] },
      { id: 'M13', name: 'Chocolate Brownie', desc: 'Warm, fudgy, served with chai', price: 70, course: 'Desserts', veg: true, soldOut: true, tagline: '', emoji: '🍫', variants: [], addOns: [] }
    ]
  };

  window.MENU_DATA = { jannah: JANNAH, greenleaf: GREENLEAF, meistani: MEISTANI };
})();
