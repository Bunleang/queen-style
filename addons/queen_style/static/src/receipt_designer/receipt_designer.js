/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const RECEIPT_SECTIONS = [
    "header",
    "info",
    "lines",
    "delivery",
    "totals",
    "pay",
    "thanks",
];

const DN_SECTIONS = ["header", "info", "lines", "delivery", "thanks"];

function parseOrder(str, defaults) {
    const allowed = new Set(defaults);
    const alias = { customer: "info", bank: "pay" };
    const out = [];
    String(str || "")
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .forEach((raw) => {
            const k = alias[raw] || raw;
            if (allowed.has(k) && !out.includes(k)) {
                out.push(k);
            }
        });
    defaults.forEach((k) => {
        if (!out.includes(k)) {
            out.push(k);
        }
    });
    return out;
}

function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
            const result = reader.result || "";
            const parts = String(result).split(",");
            resolve(parts.length > 1 ? parts[1] : parts[0]);
        };
        reader.onerror = reject;
        reader.readAsDataURL(file);
    });
}

export class QsReceiptDesigner extends Component {
    static template = "queen_style.QsReceiptDesigner";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        const action = this.props.action || {};
        const params = action.params || {};
        const ctx = action.context || {};
        let initialMode =
            params.mode || ctx.qs_print_mode || ctx.default_mode || "receipt";
        if (initialMode !== "dn" && initialMode !== "print") {
            initialMode = "receipt";
        }
        this.state = useState({
            loading: true,
            saving: false,
            dirty: false,
            savedMsg: "",
            mode: initialMode,
            settings: {},
            sample: {},
            sampleDn: {},
            logoUri: false,
            qrUri: false,
            companyId: false,
            sampleOrderName: "QS-SAMPLE",
            sectionKeys: [],
            dnSectionKeys: [],
            sections: [...RECEIPT_SECTIONS],
            dnSections: [...DN_SECTIONS],
        });
        onWillStart(async () => {
            await this.load();
        });
    }

    async load() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("qs.preorder", "get_receipt_designer_data", []);
            this.state.settings = { ...data.settings };
            this.state.sample = data.sample || {};
            this.state.sampleDn = data.sample_dn || {};
            this.state.logoUri = data.logo_uri || false;
            this.state.qrUri = data.qr_uri || false;
            this.state.companyId = data.company_id;
            this.state.sampleOrderName = data.sample_order_name || "QS-SAMPLE";
            this.state.sectionKeys = data.section_keys || [];
            this.state.dnSectionKeys = data.dn_section_keys || [];
            this.state.sections = parseOrder(data.settings.receipt_section_order, RECEIPT_SECTIONS);
            this.state.dnSections = parseOrder(data.settings.dn_section_order, DN_SECTIONS);
            this.state.dirty = false;
        } finally {
            this.state.loading = false;
        }
    }

    setMode(mode) {
        if (mode !== "dn" && mode !== "print") {
            mode = "receipt";
        }
        this.state.mode = mode;
    }

    get isReceiptLike() {
        return this.state.mode === "receipt" || this.state.mode === "print";
    }

    markDirty() {
        this.state.dirty = true;
        this.state.savedMsg = "";
        this.state.settings.receipt_section_order = this.state.sections.join(",");
        this.state.settings.dn_section_order = this.state.dnSections.join(",");
    }

    onText(ev, key) {
        this.state.settings[key] = ev.target.value;
        this.markDirty();
    }

    onToggle(key) {
        this.state.settings[key] = !this.state.settings[key];
        this.markDirty();
    }

    moveSection(index, dir) {
        const listKey = this.state.mode === "dn" ? "dnSections" : "sections";
        const arr = [...this.state[listKey]];
        const next = index + dir;
        if (next < 0 || next >= arr.length) {
            return;
        }
        const tmp = arr[index];
        arr[index] = arr[next];
        arr[next] = tmp;
        this.state[listKey] = arr;
        this.markDirty();
    }

    sectionLabel(key) {
        const keys =
            this.state.mode === "dn" ? this.state.dnSectionKeys : this.state.sectionKeys;
        const found = keys.find((s) => s.key === key);
        return found ? found.label : key;
    }

    async onImageFile(ev, kind) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) {
            return;
        }
        try {
            const b64 = await readFileAsBase64(file);
            await this.orm.call("qs.preorder", "save_receipt_image", [kind, b64]);
            const dataUrl = "data:" + (file.type || "image/png") + ";base64," + b64;
            if (kind === "logo") {
                this.state.logoUri = dataUrl;
                this.state.settings.receipt_show_logo = true;
                this.state.settings.dn_show_logo = true;
            } else {
                this.state.qrUri = dataUrl;
                this.state.settings.receipt_show_qr = true;
            }
            this.notification.add(kind === "logo" ? "Logo uploaded." : "QR uploaded.", {
                type: "success",
            });
            this.markDirty();
        } catch (err) {
            this.notification.add((err && err.message) || "Upload failed.", { type: "danger" });
        } finally {
            ev.target.value = "";
        }
    }

    async clearImage(kind) {
        await this.orm.call("qs.preorder", "save_receipt_image", [kind, false]);
        if (kind === "logo") {
            this.state.logoUri = false;
        } else {
            this.state.qrUri = false;
        }
        this.markDirty();
    }

    formatBankLine(text) {
        const raw = (text || "").trim();
        if (!raw) {
            return { label: "", value: "", suffix: "", raw: "" };
        }
        const idx = raw.indexOf(":");
        if (idx < 0) {
            return { label: "", value: raw, suffix: "", raw };
        }
        const label = raw.slice(0, idx).trim();
        const rest = raw.slice(idx + 1).trim();
        const match = rest.match(/^(.*?)(\s*\([^)]+\))\s*$/);
        if (match) {
            return {
                label,
                value: (match[1] || "").trim(),
                suffix: match[2] || "",
                raw,
            };
        }
        return { label, value: rest, suffix: "", raw };
    }

    get preview() {
        return this.state.mode === "dn" ? this.dnPreview : this.receiptPreview;
    }

    get receiptPreview() {
        const s = this.state.settings;
        const sample = this.state.sample || {};
        const banks = [
            s.receipt_bank_line_1,
            s.receipt_bank_line_2,
            s.receipt_bank_line_3,
        ].filter(Boolean);
        const bankSource =
            banks.length
                ? banks
                : sample.banks || [
                      "Account Name: Sok Dani",
                      "ABA: 001 560 546 (USD)",
                      "ACLEDA: 077 630 939 (USD/Riel)",
                  ];
        const banksFmt = bankSource.map((b) => this.formatBankLine(b));
        let logoMm = parseInt(s.receipt_logo_mm, 10);
        if (isNaN(logoMm)) {
            logoMm = 11;
        }
        logoMm = Math.max(8, Math.min(24, logoMm));
        let qrMm = parseInt(s.receipt_qr_mm, 10);
        if (isNaN(qrMm)) {
            qrMm = 16;
        }
        qrMm = Math.max(12, Math.min(28, qrMm));
        let printQrPct = parseInt(s.receipt_print_qr_pct, 10);
        if (isNaN(printQrPct)) {
            printQrPct = 82;
        }
        printQrPct = Math.max(40, Math.min(95, printQrPct));
        let bankFontPx = parseInt(s.receipt_bank_font_px, 10);
        if (isNaN(bankFontPx)) {
            bankFontPx = 11;
        }
        bankFontPx = Math.max(9, Math.min(14, bankFontPx));
        let bankLineHeight = parseFloat(s.receipt_bank_line_height);
        if (isNaN(bankLineHeight)) {
            bankLineHeight = 1.55;
        }
        bankLineHeight = Math.max(1.2, Math.min(2, bankLineHeight));
        return {
            shop_name: s.receipt_shop_name || sample.shop_name || "QUEEN-STYLE",
            shop_address: s.receipt_shop_address || sample.shop_address || "",
            title: s.receipt_title || "វិក័យប័ត្រ / Invoice",
            invoice_label: s.receipt_invoice_label || "Invoice No",
            invoice_no: sample.invoice_no || this.state.sampleOrderName,
            customer_name: sample.customer_name || "Customer",
            customer_address: sample.customer_address || "",
            customer_phone: sample.customer_phone || "",
            sale_date: sample.sale_date || "",
            remark: sample.remark || "",
            lines: sample.lines || [],
            label_total: s.receipt_label_total || "សរុប / Total",
            label_deposit: s.receipt_label_deposit || "ប្រាក់កក់ (Deposit)",
            label_due: s.receipt_label_due || "នៅខ្វះ (Amount Due)",
            label_remark: s.receipt_label_remark || "Remark",
            qr_caption: s.receipt_qr_caption || "Scan Pay",
            total_disp: sample.total_disp || "$0",
            deposit_disp: sample.deposit_disp || "$0",
            arrears_disp: sample.arrears_disp || "$0",
            delivery_free: sample.delivery_free !== false,
            delivery_fee_disp: sample.delivery_fee_disp || "$0",
            thanks_text: s.receipt_thanks_text || "",
            banks_fmt: banksFmt,
            bank_font_px: bankFontPx,
            bank_line_height: bankLineHeight,
            logo_uri: s.receipt_show_logo ? this.state.logoUri || sample.logo_uri : false,
            qr_uri: s.receipt_show_qr ? this.state.qrUri || sample.qr_uri : false,
            logo_mm: logoMm,
            qr_mm: qrMm,
            print_qr_pct: printQrPct,
            sections: this.state.sections,
            show: s,
        };
    }

    get dnPreview() {
        const s = this.state.settings;
        const sample = this.state.sampleDn || {};
        let logoMm = parseInt(s.receipt_logo_mm, 10);
        if (isNaN(logoMm)) {
            logoMm = 11;
        }
        logoMm = Math.max(8, Math.min(24, logoMm));
        let itemCount = sample.item_count;
        if (!itemCount) {
            const lines = sample.lines || [];
            itemCount = lines.reduce((sum, line) => sum + (line.qty || 1), 0) || 1;
        }
        const itemLabel =
            sample.item_count_label ||
            (itemCount === 1 ? "1 Item" : itemCount + " Items");
        return {
            shop_name: s.receipt_shop_name || sample.shop_name || "QUEEN-STYLE",
            shop_address: s.receipt_shop_address || sample.shop_address || "",
            shop_phone: s.receipt_shop_phone || sample.shop_phone || "077630939",
            title: s.dn_title || "ប័ណ្ណដឹកជញ្ជូន / Delivery Note",
            invoice_no: sample.invoice_no || this.state.sampleOrderName,
            customer_name: sample.customer_name || "Customer",
            customer_address: sample.customer_address || "",
            customer_phone: sample.customer_phone || "",
            remark: sample.remark || "",
            item_count: itemCount,
            item_count_label: itemLabel,
            label_remark: s.dn_label_remark || "Remark",
            thanks_text: s.dn_thanks_text || "Thanks for supporting us ❤️",
            logo_uri: s.dn_show_logo ? this.state.logoUri || sample.logo_uri : false,
            logo_mm: logoMm,
            sections: this.state.dnSections.filter((sec) => sec !== "sign"),
            show: s,
        };
    }

    async save() {
        this.state.saving = true;
        try {
            const payload = { ...this.state.settings };
            payload.receipt_section_order = this.state.sections.join(",");
            payload.dn_section_order = this.state.dnSections.join(",");
            await this.orm.call("qs.preorder", "save_receipt_settings", [payload]);
            this.state.dirty = false;
            this.state.savedMsg =
                this.state.mode === "print"
                    ? "Saved — next print uses this QR size."
                    : "Saved — print any order to see it.";
            const savedLabel =
                this.state.mode === "dn"
                    ? "Delivery note layout saved."
                    : this.state.mode === "print"
                    ? "Print layout saved."
                    : "Receipt layout saved.";
            this.notification.add(savedLabel, { type: "success" });
        } catch (err) {
            this.notification.add((err && err.message) || "Save failed.", { type: "danger" });
        } finally {
            this.state.saving = false;
        }
    }
}

registry.category("actions").add("queen_style.receipt_designer", QsReceiptDesigner);
