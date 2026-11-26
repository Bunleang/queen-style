{
    "name": "Queen Style - Pre-Order Management",
    "version": "18.0.1.2.160",
    "category": "Sales/Pre-Order",
    "summary": "Pre-order management for a Facebook-based clothing shop "
    "(Cambodia/Vietnam) with multi-currency, Telegram, and printing.",
    "description": """
Queen Style Pre-Order Management
=================================
Custom Odoo module for a Facebook-based clothing pre-order business.
Tracks pre-orders, deposits/balances, vendor payments (VND), expenses,
profit & loss, Telegram notifications, and printing (receipt, delivery
note, label). See QUEEN_STYLE_SPEC.md for the full specification.
""",
    "author": "Queen Style",
    "website": "https://queenstyle.example",
    "license": "LGPL-3",
    "depends": ["base", "mail", "contacts", "web", "website"],
    "post_init_hook": "post_init_hook",
    "data": [
        # security
        "security/queen_style_security.xml",
        "security/queen_style_record_rules.xml",
        "security/ir.model.access.csv",
        # data
        "data/qs_sequence_data.xml",
        "data/qs_currency_data.xml",
        "data/qs_timezone_data.xml",
        "data/qs_expense_category_data.xml",
        "data/qs_message_template_data.xml",
        "data/qs_receipt_defaults.xml",
        "data/qs_telegram_defaults.xml",
        "data/qs_payment_method_data.xml",
        "data/qs_cron_data.xml",
        # wizards
        "wizards/qs_copy_message_wizard_views.xml",
        "wizards/qs_register_payment_wizard_views.xml",
        "wizards/qs_select_orders_wizard_views.xml",
        # views
        "views/qs_preorder_views.xml",
        "views/qs_customer_payment_views.xml",
        "views/qs_payment_method_views.xml",
        "views/qs_vendor_payment_views.xml",
        "views/qs_khai_nam_receive_views.xml",
        "views/qs_expense_views.xml",
        "views/qs_return_case_views.xml",
        "views/qs_customer_credit_views.xml",
        "views/qs_master_views.xml",
        "views/qs_message_template_views.xml",
        "views/res_config_settings_views.xml",
        "views/res_partner_views.xml",
        "views/qs_report_views.xml",
        "views/qs_dashboard_views.xml",
        "views/qs_modern_report_views.xml",
        "views/qs_receipt_designer_views.xml",
        "views/qs_telegram_config_views.xml",
        "views/qs_printer_config_views.xml",
        "views/menus.xml",
        # reports
        "report/qs_paperformat.xml",
        "report/qs_receipt_report.xml",
        "report/qs_delivery_note_report.xml",
        "report/qs_label_report.xml",
        # website (phase 3)
        "views/website_templates.xml",
        # staff kiosk (mobile / tablet)
        "views/kiosk_templates.xml",
        "views/delivery_kiosk_templates.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "queen_style/static/src/js/copy_clipboard.js",
            "queen_style/static/src/webclient/qs_home_menu.js",
            "queen_style/static/src/webclient/qs_home_menu.xml",
            "queen_style/static/src/webclient/qs_home_menu.css",
            "queen_style/static/src/dashboard/qs_dashboard.js",
            "queen_style/static/src/dashboard/qs_dashboard.xml",
            "queen_style/static/src/dashboard/qs_dashboard.css",
            "queen_style/static/src/reports/qs_reports.js",
            "queen_style/static/src/reports/qs_reports.xml",
            "queen_style/static/src/reports/qs_reports.css",
            "queen_style/static/src/receipt_designer/receipt_designer.js",
            "queen_style/static/src/receipt_designer/receipt_designer.xml",
            "queen_style/static/src/receipt_designer/receipt_designer.css",
        ],
    },
    "demo": [],
    "installable": True,
    "application": True,
    "auto_install": False,
}
