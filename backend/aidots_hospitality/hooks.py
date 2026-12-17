app_name = "aidots_hospitality"
app_title = "Bit2Shop"
app_publisher = "AIDOTS / Bit2Sky India Pvt Ltd"
app_description = "Complete Restaurant & Retail POS System for ERPNext v15"
app_email = "info@aidots.com"
app_license = "mit"

# Branding
app_logo_url = "/assets/aidots_hospitality/images/easypos-logo.svg"
brand_html = '<img src="/assets/aidots_hospitality/images/easypos-logo.svg" style="height:24px">'

# Override boot info to customize Help menu
extend_bootinfo = "aidots_hospitality.branding.override_help_menu"

# Email branding
default_mail_footer = """
<div style="padding:8px 0; text-align:center; font-size:12px; color:#64748b;">
    Powered by <strong style="color:#2563EB;">Bit2Shop</strong> | Bit2Sky India
</div>
"""

# Required Apps
required_apps = ["erpnext"]

# Fixtures
fixtures = [
    {"dt": "Custom Field", "filters": [["module", "=", "Restaurant Operations"]]},
    {"dt": "Role", "filters": [["name", "in", ["Kitchen User", "Restaurant Cashier"]]]},
    {"dt": "Website Settings", "filters": [["name", "=", "Website Settings"]]},
]

# Website context for portal pages
website_context = {
    "favicon": "/assets/aidots_hospitality/images/easypos-favicon.svg",
    "splash_image": "/assets/aidots_hospitality/images/easypos-logo.svg",
}

# After Install - Create roles and permissions
after_install = "aidots_hospitality.setup.after_install"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "aidots_hospitality",
		"logo": "/assets/aidots_hospitality/images/easypos-favicon.svg",
		"title": "Bit2Shop",
		"route": "/app/pos-app-config",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
app_include_css = "/assets/aidots_hospitality/css/easypos.css"
# app_include_js = "/assets/aidots_hospitality/js/aidots_hospitality.js"

# include css in header of web template
web_include_css = "/assets/aidots_hospitality/css/easypos.css"
# web_include_js = "/assets/aidots_hospitality/js/aidots_hospitality.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "aidots_hospitality/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "aidots_hospitality/public/icons.svg"

# Website Route Rules
website_route_rules = [
    {"from_route": "/queue-status", "to_route": "queue-status"},
]

# Guest API Methods (no login required)
guest_methods = [
    "aidots_hospitality.restaurant_operations.api.queue.get_public_queue_status"
]

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Shop owners are System Managers -> land them on the backend desk
# (/app) instead of the ERPNext website portal (My Account).
role_home_page = {
	"System Manager": "app",
}

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "aidots_hospitality.utils.jinja_methods",
# 	"filters": "aidots_hospitality.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "aidots_hospitality.install.before_install"
# after_install = "aidots_hospitality.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "aidots_hospitality.uninstall.before_uninstall"
# after_uninstall = "aidots_hospitality.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "aidots_hospitality.utils.before_app_install"
# after_app_install = "aidots_hospitality.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "aidots_hospitality.utils.before_app_uninstall"
# after_app_uninstall = "aidots_hospitality.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "aidots_hospitality.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		# Run every 5 minutes to check for reminders
		"*/5 * * * *": [
			"aidots_hospitality.restaurant_operations.tasks.send_reservation_reminders",
			"aidots_hospitality.restaurant_operations.tasks.send_queue_reminders"
		]
	}
}

# Testing
# -------

# before_tests = "aidots_hospitality.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "aidots_hospitality.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "aidots_hospitality.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
before_request = ["aidots_hospitality.desk_guard.block_shop_desk"]
# after_request = ["aidots_hospitality.utils.after_request"]

# Job Events
# ----------
# before_job = ["aidots_hospitality.utils.before_job"]
# after_job = ["aidots_hospitality.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"aidots_hospitality.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []



# --- Retail per-branch catalog scoping (EasyPOS) ---
permission_query_conditions = {
    "Item": "aidots_hospitality.restaurant_operations.api.outlets.item_query_conditions",
    "Stock Reconciliation": "aidots_hospitality.restaurant_operations.api.outlets.stock_recon_query_conditions",
    "Item Group": "aidots_hospitality.restaurant_operations.api.outlets.item_group_query_conditions",
    "Sales Invoice": "aidots_hospitality.restaurant_operations.api.outlets.sales_invoice_query_conditions",
    "POS Invoice": "aidots_hospitality.restaurant_operations.api.outlets.pos_invoice_list_conditions",
    "Customer": "aidots_hospitality.restaurant_operations.api.outlets.customer_query_conditions",
    "Purchase Invoice": "aidots_hospitality.restaurant_operations.api.outlets.purchase_invoice_query_conditions",
}

doc_events = {
    "Restaurant Table": {"after_insert": "aidots_hospitality.web_ordering.auto_token_on_table_insert"},
    "Item": {"before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_item_branch"},
    "Sales Invoice": {
        "before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_sale_branch",
    },
    "POS Invoice": {
        "before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_sale_branch",
    },
    "Stock Reconciliation": {"before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_doc_branch"},
    "Item Group": {"before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_doc_branch"},
    "Customer": {"before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_customer_branch"},
    "Purchase Invoice": {"before_insert": "aidots_hospitality.restaurant_operations.api.outlets.tag_doc_branch"},
}
