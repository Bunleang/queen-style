/** @odoo-module **/

import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";

/**
 * Full-screen app grid (Enterprise-style home menu) for Community.
 */
export class QsHomeMenu extends Component {
    static template = "queen_style.QsHomeMenu";
    static props = {
        close: { type: Function },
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
        if (app.webIconData) {
            return app.webIconData.startsWith("data:image")
                ? app.webIconData
                : `data:image/png;base64,${app.webIconData}`;
        }
        return "/web/static/img/default_icon_app.png";
    }

    async onAppClick(app) {
        this.props.close();
        await this.menuService.selectMenu(app);
    }

    onKeydown(ev) {
        if (ev.key === "Escape") {
            this.props.close();
        }
    }
}

patch(NavBar.prototype, {
    setup() {
        super.setup(...arguments);
        this.qsHome = useState({ open: false });
    },
    openQsHomeMenu() {
        this.qsHome.open = true;
    },
    closeQsHomeMenu() {
        this.qsHome.open = false;
    },
});

patch(NavBar, {
    components: { ...NavBar.components, QsHomeMenu },
});
