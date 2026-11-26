/** @odoo-module **/

import { Component, onMounted, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

function money(n) {
    const v = Number(n) || 0;
    return v.toLocaleString(undefined, {
        minimumFractionDigits: v % 1 ? 2 : 0,
        maximumFractionDigits: 2,
    }) + "$";
}

function enableParentScroll(el) {
    let node = el && el.parentElement;
    while (node && node !== document.body) {
        const style = window.getComputedStyle(node);
        if (style.overflow === "hidden" || style.overflowY === "hidden") {
            node.style.overflowY = "auto";
            node.style.webkitOverflowScrolling = "touch";
        }
        node = node.parentElement;
    }
}

export class QsDashboard extends Component {
    static template = "queen_style.QsDashboard";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            loading: true,
            error: null,
            data: null,
        });
        onWillStart(async () => {
            await this.load();
        });
        onMounted(() => {
            const root = document.querySelector(".qs-dash");
            if (root) {
                enableParentScroll(root);
            }
        });
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call("qs.preorder", "get_dashboard_data", []);
            this.state.data = data;
        } catch (err) {
            this.state.error = (err && err.message) || "Failed to load dashboard.";
        } finally {
            this.state.loading = false;
        }
    }

    money(n) {
        return money(n);
    }

    openOrders(filterKey) {
        const domains = {
            today: [["order_date_only", "=", this.state.data && this.state.data.today]],
            urgent: [
                ["is_urgent", "=", true],
                ["state", "not in", ["done", "cancelled", "refunded"]],
            ],
            overdue: [["is_overdue", "=", true]],
            to_deliver: [["state", "in", ["ready", "delivering"]]],
            draft: [["state", "=", "draft"]],
            due: [
                ["amount_due", ">", 0],
                ["state", "not in", ["done", "cancelled", "refunded"]],
            ],
            all: [],
        };
        const names = {
            today: "New Today",
            urgent: "Urgent",
            overdue: "Overdue",
            to_deliver: "To Deliver",
            draft: "Drafts",
            due: "Amount Due",
            all: "All Orders",
        };
        this.action.doAction({
            type: "ir.actions.act_window",
            name: names[filterKey] || "Orders",
            res_model: "qs.preorder",
            views: [
                [false, "list"],
                [false, "kanban"],
                [false, "form"],
                [false, "graph"],
            ],
            domain: domains[filterKey] || [],
            target: "current",
        });
    }

    openOrder(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "qs.preorder",
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openReport(xmlid) {
        const modern = {
            "queen_style.action_qs_report_sales_trend": "queen_style.action_qs_modern_report_sales",
            "queen_style.action_qs_report_deposits": "queen_style.action_qs_modern_report_deposits",
            "queen_style.action_qs_report_outstanding": "queen_style.action_qs_modern_report_outstanding",
            "queen_style.action_qs_report_by_status": "queen_style.action_qs_modern_report_status",
            "queen_style.action_qs_report_by_source": "queen_style.action_qs_modern_report_source",
            "queen_style.action_qs_report_by_brand": "queen_style.action_qs_modern_report_brand",
            "queen_style.action_qs_report_pnl": "queen_style.action_qs_modern_report_pnl",
            "queen_style.action_qs_report_overdue": "queen_style.action_qs_modern_report_overdue",
        };
        this.action.doAction(modern[xmlid] || xmlid);
    }

    openKiosk() {
        this.action.doAction({
            type: "ir.actions.act_url",
            url: "/qs/kiosk",
            target: "new",
        });
    }
}

registry.category("actions").add("queen_style.dashboard", QsDashboard);
