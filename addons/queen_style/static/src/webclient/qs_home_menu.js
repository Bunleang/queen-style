/** @odoo-module **/

import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";

/** Bump when app icons change so /web/image URLs are not browser-cached. */
const QS_ICON_CACHE = "163";

/**
 * Full-screen app grid home menu (like Enterprise / Amru).
 * Opened as a client action so the navbar stays visible.
 */
export class QsHomeMenuAction extends Component {
    static template = "queen_style.QsHomeMenu";
    static props = {
        "*": true,
    };

    setup() {
        this.menuService = useService("menu");
        this.state = useState({ query: "" });
        this.searchRef = useRef("search");
        onMounted(() => {
            this.searchRef.el?.focus();
        });
    }

    get apps() {
        const q = (this.state.query || "").trim().toLowerCase();
        return this.menuService.getApps().filter((app) => {
            if (!q) {
                return true;
            }
            return (app.name || "").toLowerCase().includes(q);
        });
    }

    iconSrc(app) {
        // Prefer /web/image so icon updates after module upgrade (session
        // webIconData base64 stays stale until a full menus reload).
        if (app.id) {
            return `/web/image/ir.ui.menu/${app.id}/web_icon_data?unique=${QS_ICON_CACHE}-${app.id}`;
        }
        const data = app.webIconData;
        if (!data) {
            return "/web/static/img/default_icon_app.png";
        }
        if (data.startsWith("data:image") || data.startsWith("/")) {
            return data;
        }
        return `data:image/png;base64,${data}`;
    }

    async onAppClick(app) {
        await this.menuService.selectMenu(app);
    }

    onKeydown(ev) {
        if (ev.key === "Escape") {
            this.state.query = "";
        }
    }
}

registry.category("actions").add("queen_style.home_menu", QsHomeMenuAction);

patch(NavBar.prototype, {
    /**
     * Desktop 9-dot: open fullscreen home grid instead of text dropdown.
     */
    openQsHomeMenu() {
        this.actionService.doAction(
            {
                type: "ir.actions.client",
                tag: "queen_style.home_menu",
                name: "Home Menu",
                target: "main",
            },
            { clearBreadcrumbs: true }
        );
    },
});
