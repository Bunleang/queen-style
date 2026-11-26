# -*- coding: utf-8 -*-
"""ESC/POS WiFi print — same receipt PNG as PDF/download, scaled to 80mm."""
import logging
import os
import socket
import subprocess
import tempfile
from io import BytesIO

from odoo import models

_logger = logging.getLogger(__name__)

ESC = b"\x1b"
GS = b"\x1d"

# Thermal render: wider canvas so larger fonts/QR stay sharp, then scale to paper.
RECEIPT_IMAGE_WIDTH = 560
# 80mm thermal printable width @ ~203dpi.
PAPER_80MM_DOTS = 576


class QsEscPosService(models.AbstractModel):
    _name = "queen_style.escpos_service"
    _description = "Queen Style ESC/POS Printer Service"

    def _cfg(self):
        ICP = self.env["ir.config_parameter"].sudo()
        port = ICP.get_param("queen_style.printer_wifi_port", "9100")
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = 9100
        width = ICP.get_param("queen_style.printer_paper_chars", "42")
        try:
            width = int(width)
        except (TypeError, ValueError):
            width = 42
        # 32→58mm · 42/48→80mm
        dots = {32: 384, 42: PAPER_80MM_DOTS, 48: PAPER_80MM_DOTS}.get(
            width, PAPER_80MM_DOTS
        )
        return {
            "enabled": ICP.get_param("queen_style.printer_enabled", "False")
            in ("1", "True", "true"),
            "mode": ICP.get_param("queen_style.printer_mode", "wifi") or "wifi",
            "host": (ICP.get_param("queen_style.printer_wifi_host") or "").strip(),
            "port": port,
            "auto_cut": ICP.get_param("queen_style.printer_auto_cut", "True")
            in ("1", "True", "true"),
            "cut_partial": ICP.get_param("queen_style.printer_cut_partial", "False")
            in ("1", "True", "true"),
            "chars": max(32, min(64, width)),
            "dots": dots,
            "feed_lines": int(ICP.get_param("queen_style.printer_feed_lines", "3") or 3),
        }

    def _render_qweb_png(self, order, template_xmlid, width=None):
        """Render QWeb HTML → PNG via wkhtmltoimage (thermal context)."""
        order.ensure_one()
        width = int(width or RECEIPT_IMAGE_WIDTH)
        order_print = order.with_context(qs_thermal_print=True)
        html = self.env["ir.qweb"]._render(template_xmlid, {"docs": order_print})
        html_bytes = html if isinstance(html, bytes) else html.encode("utf-8")
        html_fd, html_path = tempfile.mkstemp(suffix=".html")
        png_path = html_path[:-5] + ".png"
        try:
            with os.fdopen(html_fd, "wb") as f:
                f.write(html_bytes)
            proc = subprocess.run(
                [
                    "wkhtmltoimage",
                    "--width",
                    str(width),
                    "--quality",
                    "100",
                    "--disable-smart-width",
                    "--encoding",
                    "utf-8",
                    "--load-error-handling",
                    "ignore",
                    html_path,
                    png_path,
                ],
                timeout=45,
                capture_output=True,
            )
            if not (os.path.exists(png_path) and os.path.getsize(png_path)):
                raise RuntimeError(
                    "wkhtmltoimage failed (exit %s): %s"
                    % (proc.returncode, proc.stderr.decode(errors="replace")[:400])
                )
            with open(png_path, "rb") as f:
                return f.read()
        finally:
            for path in (html_path, png_path):
                if os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError:
                        pass

    def render_receipt_png(self, order, width=None):
        """Sales receipt image (prices + QR)."""
        return self._render_qweb_png(
            order, "queen_style.report_qs_receipt_image", width=width
        )

    def render_delivery_note_png(self, order, width=None):
        """Delivery note image — no prices, no QR."""
        return self._render_qweb_png(
            order, "queen_style.report_qs_delivery_note_image", width=width
        )

    def _pil_to_raster_bands(self, img, max_band=200):
        try:
            from PIL import Image, ImageOps, ImageEnhance
        except ImportError:
            return b""

        if img.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        img = ImageOps.grayscale(img)
        # Light density: mild contrast + higher threshold = less bold / clearer
        img = ImageEnhance.Contrast(img).enhance(1.08)
        img = ImageEnhance.Brightness(img).enhance(1.12)
        img = img.point(lambda x: 0 if x < 140 else 255, mode="1")
        width, height = img.size
        row_bytes = (width + 7) // 8
        pixels = img.load()
        out = bytearray()
        y0 = 0
        while y0 < height:
            band_h = min(max_band, height - y0)
            payload = bytearray()
            for y in range(y0, y0 + band_h):
                for bx in range(row_bytes):
                    byte = 0
                    for bit in range(8):
                        x = bx * 8 + bit
                        if x < width and pixels[x, y] == 0:
                            byte |= 0x80 >> bit
                    payload.append(byte)
            out += (
                GS
                + b"v0\x00"
                + bytes([row_bytes & 0xFF, (row_bytes >> 8) & 0xFF])
                + bytes([band_h & 0xFF, (band_h >> 8) & 0xFF])
                + payload
            )
            y0 += band_h
        return bytes(out)

    def _crop_white_margins(self, img, top_keep=2, bottom_keep=4, thresh=248):
        """Trim blank paper at top/bottom so thermal doesn't waste length."""
        try:
            from PIL import Image
        except ImportError:
            return img
        gray = img.convert("L")
        w, h = gray.size
        px = gray.load()
        top = 0
        while top < h - 1:
            if any(px[x, top] < thresh for x in range(0, w, 2)):
                break
            top += 1
        bottom = h - 1
        while bottom > top:
            if any(px[x, bottom] < thresh for x in range(0, w, 2)):
                break
            bottom -= 1
        top = max(0, top - top_keep)
        bottom = min(h - 1, bottom + bottom_keep)
        if bottom <= top:
            return img
        return img.crop((0, top, w, bottom + 1))

    def _png_to_escpos(self, png_bytes, target_width=PAPER_80MM_DOTS):
        """Scale receipt image to full 80mm width, then ESC/POS raster."""
        try:
            from PIL import Image
        except ImportError:
            return b""
        img = Image.open(BytesIO(png_bytes))
        if img.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        # Remove wasted blank at top (and bottom)
        img = self._crop_white_margins(img)
        w, h = img.size
        if w <= 0:
            return b""
        # Fit full paper width (large on 80mm)
        new_w = int(target_width)
        new_h = max(1, int(round(h * (new_w / float(w)))))
        resample = getattr(
            getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS
        )
        img = img.resize((new_w, new_h), resample)
        return self._pil_to_raster_bands(img)

    def _build_png_print_bytes(self, png):
        cfg = self._cfg()
        out = bytearray()
        out += ESC + b"@"
        # Density is handled in image threshold — do not send ESC 7 heat
        # bytes (0x50 = ASCII "P"); many printers print that as a stray P.
        out += ESC + b"a\x00"  # left align (full-width raster)
        raster = self._png_to_escpos(png, target_width=cfg["dots"])
        if not raster:
            raise RuntimeError("Could not build print image for printer.")
        out += raster
        # Short feed before cut — less blank paper
        feed = max(1, min(3, cfg["feed_lines"]))
        out += ESC + b"d" + bytes([feed])
        if cfg["auto_cut"]:
            out += GS + b"V" + (b"\x01" if cfg["cut_partial"] else b"\x00")
        return bytes(out)

    def build_receipt_bytes(self, order):
        """Sales receipt — with prices + QR."""
        order.ensure_one()
        png = self.render_receipt_png(order, width=RECEIPT_IMAGE_WIDTH)
        return self._build_png_print_bytes(png)

    def build_delivery_note_bytes(self, order):
        """Delivery note — no prices, no QR (courier slip)."""
        order.ensure_one()
        png = self.render_delivery_note_png(order, width=RECEIPT_IMAGE_WIDTH)
        return self._build_png_print_bytes(png)

    def send_tcp(self, data, host=None, port=None, timeout=30):
        cfg = self._cfg()
        host = (host or cfg["host"] or "").strip()
        port = int(port or cfg["port"] or 9100)
        if not host:
            return False, "Printer IP / host is not set."
        if not data:
            return False, "Nothing to print."
        try:
            with socket.create_connection((host, port), timeout=timeout) as sock:
                view = memoryview(data)
                for i in range(0, len(view), 4096):
                    sock.sendall(view[i : i + 4096])
            return True, "Printed to %s:%s" % (host, port)
        except OSError as exc:
            _logger.warning("ESC/POS TCP print failed %s:%s — %s", host, port, exc)
            return False, "Cannot reach printer %s:%s (%s)" % (host, port, exc)

    def _print_wifi(self, order, kind="receipt"):
        try:
            if kind == "delivery_note":
                data = self.build_delivery_note_bytes(order)
            else:
                data = self.build_receipt_bytes(order)
        except Exception as exc:
            _logger.exception("thermal print build failed (%s)", kind)
            return False, str(exc)
        return self.send_tcp(data)

    def print_order_wifi(self, order):
        return self._print_wifi(order, kind="receipt")

    def print_delivery_note_wifi(self, order):
        return self._print_wifi(order, kind="delivery_note")
