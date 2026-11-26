import io
import logging
import os
import subprocess
import tempfile

from odoo import http
from odoo.http import content_disposition, request

_logger = logging.getLogger(__name__)

try:
    from PIL import Image, ImageEnhance, ImageFilter
except ImportError:  # pragma: no cover
    Image = None

# Only these pre-approved reports can be reached through these routes -
# never let the URL pick an arbitrary report/model.
ALLOWED_REPORTS = {
    "receipt": "queen_style.action_report_qs_receipt",
    "delivery_note": "queen_style.action_report_qs_delivery_note",
    "label": "queen_style.action_report_qs_label",
}

# Only the receipt has a self-contained "image" template (no Bootstrap/web
# asset bundle dependency), so only it can be exported as a PNG.
# Tuple: (template_xmlid, render_width_px, upscale)
# Render tall 80mm layout, then LANCZOS-upscale for sharp Telegram/phone shares.
IMAGE_TEMPLATES = {
    "receipt": ("queen_style.report_qs_receipt_image", 400, 3),
}


class QueenStyleReportController(http.Controller):
    """Serve Queen Style print reports as an inline PDF preview (instead of
    the browser immediately downloading the file) and as a downloadable PNG
    image of the receipt (Section 5.9/11 printing requirements)."""

    @http.route(
        ["/queen_style/report/preview/<string:report_key>/<int:doc_id>"],
        type="http",
        auth="user",
    )
    def preview_report(self, report_key, doc_id, **kwargs):
        xmlid = ALLOWED_REPORTS.get(report_key)
        order = xmlid and request.env["qs.preorder"].browse(doc_id).exists()
        if not order:
            return request.not_found()
        pdf_content, _report_type = request.env["ir.actions.report"]._render_qweb_pdf(
            xmlid, [doc_id]
        )
        headers = [
            ("Content-Type", "application/pdf"),
            ("Content-Length", len(pdf_content)),
            (
                "Content-Disposition",
                content_disposition("%s.pdf" % order.name, disposition_type="inline"),
            ),
        ]
        return request.make_response(pdf_content, headers=headers)

    @http.route(
        ["/queen_style/report/image/<string:report_key>/<int:doc_id>"],
        type="http",
        auth="user",
    )
    def download_report_image(self, report_key, doc_id, **kwargs):
        template_info = IMAGE_TEMPLATES.get(report_key)
        order = template_info and request.env["qs.preorder"].browse(doc_id).exists()
        if not order:
            return request.not_found()
        template_xmlid, width, upscale = template_info
        html = request.env["ir.qweb"]._render(template_xmlid, {"docs": order})
        try:
            image_content = self._html_to_png(html, width=width, upscale=upscale)
        except Exception:
            _logger.exception("Failed to render %s as an image for order %s", report_key, doc_id)
            return request.not_found()
        headers = [
            ("Content-Type", "image/png"),
            ("Content-Length", len(image_content)),
            ("Content-Disposition", content_disposition("%s.png" % order.name)),
        ]
        return request.make_response(image_content, headers=headers)

    @staticmethod
    def _html_to_png(html, width=400, upscale=3):
        """Render tall receipt HTML with wkhtmltoimage, then upscale for retina/Telegram."""
        html_bytes = html if isinstance(html, bytes) else html.encode("utf-8")
        html_fd, html_path = tempfile.mkstemp(suffix=".html")
        png_path = html_path[:-5] + ".png"
        try:
            with os.fdopen(html_fd, "wb") as f:
                f.write(html_bytes)
            proc = subprocess.run(
                [
                    "wkhtmltoimage",
                    "--width", str(int(width)),
                    "--quality", "100",
                    "--disable-smart-width",
                    "--encoding", "utf-8",
                    "--load-error-handling", "ignore",
                    html_path,
                    png_path,
                ],
                timeout=45,
                capture_output=True,
            )
            if not (os.path.exists(png_path) and os.path.getsize(png_path)):
                raise RuntimeError(
                    "wkhtmltoimage produced no output (exit %s): %s"
                    % (proc.returncode, proc.stderr.decode(errors="replace"))
                )
            with open(png_path, "rb") as f:
                raw = f.read()
            if not Image or not upscale or upscale <= 1:
                return raw
            im = Image.open(io.BytesIO(raw)).convert("RGBA")
            # Pillow <10 uses Image.LANCZOS; newer uses Image.Resampling.LANCZOS
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
            hi = im.resize((im.width * int(upscale), im.height * int(upscale)), resample)
            hi = hi.filter(ImageFilter.UnsharpMask(radius=1.4, percent=140, threshold=2))
            hi = ImageEnhance.Contrast(hi).enhance(1.1)
            hi = ImageEnhance.Sharpness(hi).enhance(1.15)
            out = io.BytesIO()
            hi.save(out, format="PNG", optimize=True)
            return out.getvalue()
        finally:
            for path in (html_path, png_path):
                if os.path.exists(path):
                    os.remove(path)
