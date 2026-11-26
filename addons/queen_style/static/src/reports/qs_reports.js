/** @odoo-module **/

import { Component, onMounted, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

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

const REPORT_NAV = [
    { key: "sales_trend", label: "Sales Trend" },
    { key: "deposits", label: "Deposits" },
    { key: "outstanding", label: "Outstanding" },
    { key: "by_status", label: "By Status" },
    { key: "by_source", label: "By Source" },
    { key: "by_brand", label: "Brand Performance" },
    { key: "pnl", label: "Profit & Loss" },
    { key: "vendor_cost", label: "Vendor Cost" },
    { key: "overdue", label: "Overdue Report" },
];

export class QsReports extends Component {
    static template = "queen_style.QsReports";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.reportNav = REPORT_NAV;
        const action = this.props.action || {};
        const params = action.params || {};
        const ctx = action.context || {};
        const initial =
            params.report_key || ctx.qs_report_key || "sales_trend";
        this.state = useState({
            loading: true,
            error: null,
            reportKey: initial,
            data: null,
        });
        onWillStart(async () => {
            await this.load();
        });
        onMounted(() => {
            const root = document.querySelector(".qs-rep");
            if (root) {
                enableParentScroll(root);
            }
        });
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call("qs.preorder", "get_modern_report", [
                this.state.reportKey,
            ]);
            this.state.data = data;
            this.state.reportKey = data.key || this.state.reportKey;
        } catch (err) {
            this.state.error = (err && err.message) || "Failed to load report.";
        } finally {
            this.state.loading = false;
        }
    }

    async selectReport(key) {
        if (key === this.state.reportKey && this.state.data) {
            return;
        }
        this.state.reportKey = key;
        await this.load();
    }

    cellValue(row, col) {
        const v = row[col.key];
        if (v === null || v === undefined || v === "") {
            return "—";
        }
        if (col.money) {
            const n = Number(v) || 0;
            return (
                n.toLocaleString(undefined, {
                    minimumFractionDigits: n % 1 ? 2 : 0,
                    maximumFractionDigits: 2,
                }) + "$"
            );
        }
        return v;
    }

    openClassic() {
        const xmlid = this.state.data && this.state.data.classic_xmlid;
        if (xmlid) {
            this.action.doAction(xmlid);
        }
    }

    openRow(row) {
        if (!row || !row.id) {
            return;
        }
        const model =
            (this.state.data && this.state.data.model) || "qs.preorder";
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: row.id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("queen_style.modern_reports", QsReports);
