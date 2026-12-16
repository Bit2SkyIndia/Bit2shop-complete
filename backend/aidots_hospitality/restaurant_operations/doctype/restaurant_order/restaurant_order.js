// Copyright (c) 2024, Aidots and contributors
// For license information, please see license.txt

frappe.ui.form.on('Restaurant Order', {
    setup: function(frm) {
        // Initialize cart
        frm.cart = [];
        frm.menu_items_data = [];
    },

    refresh: function(frm) {
        // Add custom buttons
        frm.events.add_action_buttons(frm);

        // Load POS Profile if not set
        if (!frm.doc.pos_profile) {
            frm.events.load_pos_profile(frm);
        }

        // Load tables if order type requires table
        if (frm.doc.requires_table) {
            frm.events.load_tables(frm);
        }

        // Load menu items
        frm.events.load_menu_items(frm);

        // Render cart
        frm.events.render_cart(frm);

        // Set current user as waiter
        if (!frm.doc.waiter) {
            frm.set_value('waiter', frappe.session.user);
        }
    },

    add_action_buttons: function(frm) {
        frm.page.clear_primary_action();
        frm.page.clear_secondary_action();

        // Primary action - Send to Kitchen (KOT)
        frm.page.set_primary_action(__('Send to Kitchen'), function() {
            frm.events.sync_order(frm, true);
        }, 'fa fa-cutlery');

        // Secondary action - Save Order
        frm.page.set_secondary_action(__('Save Order'), function() {
            frm.events.sync_order(frm, false);
        });

        // Add billing button if order exists
        if (frm.doc.current_invoice) {
            frm.add_custom_button(__('Proceed to Billing'), function() {
                frm.events.open_billing(frm);
            }, __('Actions'));

            frm.add_custom_button(__('Cancel Order'), function() {
                frm.events.cancel_order(frm);
            }, __('Actions'));
        }
    },

    load_pos_profile: function(frm) {
        frappe.call({
            method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.get_user_pos_profile',
            callback: function(r) {
                if (r.message) {
                    let profile = r.message;
                    frm.set_value('pos_profile', profile.name);

                    if (profile.customer) {
                        frm.set_value('customer', profile.customer);
                    }
                    if (profile.custom_default_order_type && !frm.doc.order_type) {
                        frm.set_value('order_type', profile.custom_default_order_type);
                    }
                }
            }
        });
    },

    order_type: function(frm) {
        if (frm.doc.order_type) {
            frappe.call({
                method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.get_order_type_settings',
                args: { order_type: frm.doc.order_type },
                callback: function(r) {
                    if (r.message) {
                        frm.set_value('requires_table', r.message.requires_table || 0);
                        frm.set_value('requires_address', r.message.requires_address || 0);

                        if (r.message.requires_table) {
                            frm.events.load_tables(frm);
                        } else {
                            frm.set_value('restaurant_table', '');
                            let wrapper = frm.get_field('table_list').$wrapper;
                            if (wrapper) wrapper.html('');
                        }
                    }
                }
            });
        } else {
            frm.set_value('requires_table', 0);
            frm.set_value('requires_address', 0);
        }
    },

    item_search: function(frm) {
        frm.events.filter_menu_items(frm);
    },

    course_filter: function(frm) {
        frm.events.filter_menu_items(frm);
    },

    // ==================== TABLE SELECTION ====================
    load_tables: function(frm) {
        frappe.call({
            method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.get_available_tables',
            callback: function(r) {
                if (r.message) {
                    frm.events.render_tables(frm, r.message);
                }
            }
        });
    },

    render_tables: function(frm, tables) {
        let wrapper = frm.get_field('table_list').$wrapper;
        wrapper.empty();

        if (!tables || tables.length === 0) {
            wrapper.html('<div class="text-muted p-3">No available tables found</div>');
            return;
        }

        // Group tables by room
        let rooms = {};
        tables.forEach(table => {
            if (!rooms[table.restaurant_room]) {
                rooms[table.restaurant_room] = [];
            }
            rooms[table.restaurant_room].push(table);
        });

        let html = '<div class="table-selection p-2">';

        for (let room in rooms) {
            let roomDisplayName = room.includes(' - ') ? room.split(' - ').pop() : room;

            html += `
                <div class="room-section mb-4">
                    <h6 class="text-muted mb-3">${roomDisplayName}</h6>
                    <div class="table-grid" style="display: flex; flex-wrap: wrap; gap: 10px;">
            `;

            rooms[room].forEach(table => {
                let isSelected = frm.doc.restaurant_table === table.name;
                let statusClass = isSelected ? 'btn-primary' : 'btn-outline-secondary';
                let tableName = table.name.split('-').pop();

                html += `
                    <button type="button"
                            class="btn ${statusClass} table-btn"
                            data-table="${table.name}"
                            style="width: 100px; height: 80px; display: flex; flex-direction: column; align-items: center; justify-content: center;">
                        <i class="fa fa-table fa-lg mb-1"></i>
                        <span>${tableName}</span>
                        <small>${table.no_of_seats || 4} seats</small>
                    </button>
                `;
            });

            html += '</div></div>';
        }

        html += '</div>';
        wrapper.html(html);

        wrapper.find('.table-btn').on('click', function() {
            let tableName = $(this).data('table');
            frm.set_value('restaurant_table', tableName);
            wrapper.find('.table-btn').removeClass('btn-primary').addClass('btn-outline-secondary');
            $(this).removeClass('btn-outline-secondary').addClass('btn-primary');
            frappe.show_alert({ message: __('Table {0} selected', [tableName]), indicator: 'green' });
        });
    },

    // ==================== MENU ITEMS ====================
    load_menu_items: function(frm) {
        frappe.call({
            method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.get_menu_items_for_order',
            callback: function(r) {
                if (r.message && r.message.length > 0) {
                    frm.menu_items_data = r.message;
                    frm.events.render_menu_items(frm, r.message);
                } else {
                    frm.get_field('menu_items').$wrapper.html(
                        '<div class="text-muted p-3">No menu found. Please create a Restaurant Menu first.</div>'
                    );
                }
            }
        });
    },

    filter_menu_items: function(frm) {
        let searchTerm = (frm.doc.item_search || '').toLowerCase();
        let courseFilter = frm.doc.course_filter || '';

        let filteredItems = frm.menu_items_data.filter(item => {
            let matchesSearch = !searchTerm ||
                (item.item_name || '').toLowerCase().includes(searchTerm) ||
                (item.item || '').toLowerCase().includes(searchTerm);
            let matchesCourse = !courseFilter || item.course === courseFilter;
            return matchesSearch && matchesCourse;
        });

        frm.events.render_menu_items(frm, filteredItems);
    },

    render_menu_items: function(frm, items) {
        let wrapper = frm.get_field('menu_items').$wrapper;
        wrapper.empty();

        if (!items || items.length === 0) {
            wrapper.html('<div class="text-muted p-3">No items found</div>');
            return;
        }

        // Group by course
        let courses = {};
        items.forEach(item => {
            let course = item.course || 'Uncategorized';
            if (!courses[course]) {
                courses[course] = [];
            }
            courses[course].push(item);
        });

        let html = '<div class="menu-items-container">';

        for (let course in courses) {
            html += `
                <div class="course-section mb-4">
                    <h6 class="course-title bg-light p-2 mb-3 rounded">${course}</h6>
                    <div class="items-grid" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px;">
            `;

            courses[course].forEach(item => {
                html += `
                    <div class="menu-item-card"
                         data-item="${item.item}"
                         data-item-name="${item.item_name || item.item}"
                         data-rate="${item.rate || 0}"
                         data-course="${item.course || ''}"
                         style="border: 1px solid var(--border-color); border-radius: 8px; padding: 12px; cursor: pointer; transition: all 0.2s;">
                        <div class="item-name font-weight-bold text-truncate" title="${item.item_name || item.item}">
                            ${item.item_name || item.item}
                        </div>
                        <div class="item-price text-primary font-weight-bold mt-2">
                            ${format_currency(item.rate || 0)}
                        </div>
                        <button class="btn btn-xs btn-primary w-100 mt-2 add-to-cart-btn">
                            <i class="fa fa-plus"></i> Add
                        </button>
                    </div>
                `;
            });

            html += '</div></div>';
        }

        html += '</div>';

        // Add styles
        html += `
            <style>
                .menu-item-card:hover {
                    border-color: var(--primary) !important;
                    box-shadow: 0 2px 8px rgba(0,0,0,0.1);
                }
            </style>
        `;

        wrapper.html(html);

        // Add click handlers
        wrapper.find('.menu-item-card').on('click', function(e) {
            if (!$(e.target).hasClass('add-to-cart-btn') && !$(e.target).closest('.add-to-cart-btn').length) {
                let item = {
                    item: $(this).data('item'),
                    item_name: $(this).data('item-name'),
                    rate: parseFloat($(this).data('rate')) || 0,
                    course: $(this).data('course')
                };
                frm.events.add_to_cart(frm, item);
            }
        });

        wrapper.find('.add-to-cart-btn').on('click', function(e) {
            e.stopPropagation();
            let card = $(this).closest('.menu-item-card');
            let item = {
                item: card.data('item'),
                item_name: card.data('item-name'),
                rate: parseFloat(card.data('rate')) || 0,
                course: card.data('course')
            };
            frm.events.add_to_cart(frm, item);
        });
    },

    // ==================== CART FUNCTIONS ====================
    add_to_cart: function(frm, item) {
        // Check if item already in cart
        let existingItem = frm.cart.find(i => i.item === item.item);

        if (existingItem) {
            existingItem.qty += 1;
            existingItem.amount = existingItem.qty * existingItem.rate;
        } else {
            frm.cart.push({
                item: item.item,
                item_name: item.item_name,
                qty: 1,
                rate: item.rate,
                amount: item.rate,
                course: item.course,
                comments: ''
            });
        }

        frm.events.sync_cart_to_items(frm);
        frm.events.render_cart(frm);
        frm.events.calculate_totals(frm);

        frappe.show_alert({
            message: __('Added {0} to cart', [item.item_name]),
            indicator: 'green'
        });
    },

    update_cart_qty: function(frm, item_code, qty) {
        let item = frm.cart.find(i => i.item === item_code);
        if (item) {
            if (qty <= 0) {
                frm.events.remove_from_cart(frm, item_code);
            } else {
                item.qty = qty;
                item.amount = item.qty * item.rate;
                frm.events.sync_cart_to_items(frm);
                frm.events.render_cart(frm);
                frm.events.calculate_totals(frm);
            }
        }
    },

    remove_from_cart: function(frm, item_code) {
        frm.cart = frm.cart.filter(i => i.item !== item_code);
        frm.events.sync_cart_to_items(frm);
        frm.events.render_cart(frm);
        frm.events.calculate_totals(frm);
    },

    sync_cart_to_items: function(frm) {
        // Clear items table and add from cart
        frm.clear_table('items');

        frm.cart.forEach(cartItem => {
            let row = frm.add_child('items');
            row.item = cartItem.item;
            row.item_name = cartItem.item_name;
            row.qty = cartItem.qty;
            row.rate = cartItem.rate;
            row.amount = cartItem.amount;
            row.course = cartItem.course;
            row.comments = cartItem.comments || '';
        });

        frm.refresh_field('items');
    },

    render_cart: function(frm) {
        let wrapper = frm.get_field('cart_items').$wrapper;
        wrapper.empty();

        if (!frm.cart || frm.cart.length === 0) {
            wrapper.html(`
                <div class="text-center text-muted p-4">
                    <i class="fa fa-shopping-cart fa-3x mb-3"></i>
                    <p>Your cart is empty</p>
                    <p class="small">Select items from the Menu tab to add them here</p>
                </div>
            `);
            return;
        }

        let html = `
            <div class="cart-container">
                <table class="table table-sm">
                    <thead class="bg-light">
                        <tr>
                            <th>Item</th>
                            <th style="width: 120px;">Qty</th>
                            <th style="width: 100px;" class="text-right">Rate</th>
                            <th style="width: 100px;" class="text-right">Amount</th>
                            <th style="width: 50px;"></th>
                        </tr>
                    </thead>
                    <tbody>
        `;

        frm.cart.forEach(item => {
            html += `
                <tr data-item="${item.item}">
                    <td>
                        <div class="font-weight-bold">${item.item_name}</div>
                        <small class="text-muted">${item.course || ''}</small>
                    </td>
                    <td>
                        <div class="input-group input-group-sm">
                            <button class="btn btn-outline-secondary qty-minus" type="button">-</button>
                            <input type="number" class="form-control text-center qty-input" value="${item.qty}" min="1" style="width: 50px;">
                            <button class="btn btn-outline-secondary qty-plus" type="button">+</button>
                        </div>
                    </td>
                    <td class="text-right">${format_currency(item.rate)}</td>
                    <td class="text-right font-weight-bold">${format_currency(item.amount)}</td>
                    <td>
                        <button class="btn btn-xs btn-danger remove-item" title="Remove">
                            <i class="fa fa-trash"></i>
                        </button>
                    </td>
                </tr>
            `;
        });

        html += `
                    </tbody>
                </table>
            </div>
        `;

        wrapper.html(html);

        // Add event handlers
        wrapper.find('.qty-minus').on('click', function() {
            let row = $(this).closest('tr');
            let itemCode = row.data('item');
            let currentQty = parseInt(row.find('.qty-input').val()) || 1;
            frm.events.update_cart_qty(frm, itemCode, currentQty - 1);
        });

        wrapper.find('.qty-plus').on('click', function() {
            let row = $(this).closest('tr');
            let itemCode = row.data('item');
            let currentQty = parseInt(row.find('.qty-input').val()) || 1;
            frm.events.update_cart_qty(frm, itemCode, currentQty + 1);
        });

        wrapper.find('.qty-input').on('change', function() {
            let row = $(this).closest('tr');
            let itemCode = row.data('item');
            let newQty = parseInt($(this).val()) || 1;
            frm.events.update_cart_qty(frm, itemCode, newQty);
        });

        wrapper.find('.remove-item').on('click', function() {
            let row = $(this).closest('tr');
            let itemCode = row.data('item');
            frm.events.remove_from_cart(frm, itemCode);
        });
    },

    // ==================== TOTALS CALCULATION ====================
    calculate_totals: function(frm) {
        let netTotal = 0;

        frm.cart.forEach(item => {
            netTotal += item.amount;
        });

        let discount = flt(frm.doc.discount_amount) || 0;
        let grandTotal = netTotal - discount;

        frm.set_value('net_total', netTotal);
        frm.set_value('grand_total', grandTotal);
    },

    discount_amount: function(frm) {
        frm.events.calculate_totals(frm);
    },

    // ==================== ORDER SYNC ====================
    sync_order: function(frm, generate_kot = false) {
        // Validate
        if (!frm.doc.order_type) {
            frappe.msgprint(__('Please select Order Type'));
            return;
        }

        if (!frm.doc.customer) {
            frappe.msgprint(__('Please select Customer'));
            return;
        }

        if (frm.doc.requires_table && !frm.doc.restaurant_table) {
            frappe.msgprint(__('Please select a Table'));
            return;
        }

        if (frm.cart.length === 0) {
            frappe.msgprint(__('Please add items to cart'));
            return;
        }

        // Prepare items for API
        let items = frm.cart.map(item => ({
            item: item.item,
            item_name: item.item_name,
            qty: item.qty,
            rate: item.rate,
            comments: item.comments || ''
        }));

        frappe.call({
            method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.sync_order',
            args: {
                items: JSON.stringify(items),
                customer: frm.doc.customer,
                order_type: frm.doc.order_type,
                pos_profile: frm.doc.pos_profile,
                table: frm.doc.restaurant_table || null,
                invoice: frm.doc.current_invoice || null,
                no_of_pax: frm.doc.no_of_pax || 1,
                comments: frm.doc.comments || '',
                waiter: frm.doc.waiter || frappe.session.user
            },
            freeze: true,
            freeze_message: generate_kot ? __('Sending to Kitchen...') : __('Saving Order...'),
            callback: function(r) {
                if (r.message) {
                    frm.set_value('current_invoice', r.message.name);

                    frappe.show_alert({
                        message: generate_kot ? __('Order sent to kitchen!') : __('Order saved successfully!'),
                        indicator: 'green'
                    });

                    frm.events.add_action_buttons(frm);
                }
            }
        });
    },

    // ==================== BILLING ====================
    open_billing: function(frm) {
        if (frm.doc.current_invoice) {
            frappe.set_route('Form', 'POS Invoice', frm.doc.current_invoice);
        }
    },

    cancel_order: function(frm) {
        frappe.confirm(
            __('Are you sure you want to cancel this order?'),
            function() {
                frappe.call({
                    method: 'aidots_hospitality.restaurant_operations.doctype.restaurant_order.restaurant_order.cancel_order',
                    args: {
                        invoice: frm.doc.current_invoice
                    },
                    callback: function(r) {
                        if (r.message && r.message.status === 'success') {
                            frappe.show_alert({
                                message: __('Order cancelled'),
                                indicator: 'red'
                            });
                            frm.set_value('current_invoice', '');
                            frm.cart = [];
                            frm.events.render_cart(frm);
                            frm.events.calculate_totals(frm);
                            frm.events.add_action_buttons(frm);
                        }
                    }
                });
            }
        );
    }
});
