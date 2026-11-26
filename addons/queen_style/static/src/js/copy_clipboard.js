/** @odoo-module **/

/**
 * Queen Style: "Copy to Clipboard" button on the Copy Message wizard
 * (Section 5.3). Uses navigator.clipboard and shows a small notification.
 * Intercepts clicks on .o_qs_copy_message_btn before Odoo's normal button
 * handling, reading the textarea value from the same form.
 */

document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest(".o_qs_copy_message_btn");
    if (!btn) {
        return;
    }
    const form = btn.closest(".o_form_view") || btn.closest("form");
    if (!form) {
        return;
    }
    const textArea = form.querySelector(".o_qs_copy_message_text textarea, .o_qs_copy_message_text .o_field_text");
    const text = textArea ? (textArea.value || textArea.innerText || "") : "";
    if (text && navigator.clipboard && navigator.clipboard.writeText) {
        try {
            await navigator.clipboard.writeText(text);
        } catch (err) {
            // Clipboard API can fail (permissions, insecure context); the
            // server-side action_copy just closes the dialog regardless.
            console.warn("Queen Style: clipboard copy failed", err);
        }
    }
    // Do not preventDefault/stopPropagation: let the normal Odoo button
    // click continue so action_copy() still runs and closes the wizard.
}, true);
