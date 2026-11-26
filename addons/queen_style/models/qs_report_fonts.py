# -*- coding: utf-8 -*-
"""Embed Noto Sans Khmer so wkhtmltopdf / wkhtmltoimage render Khmer glyphs."""
import base64
import logging
from pathlib import Path

from markupsafe import Markup
from odoo import api, models

_logger = logging.getLogger(__name__)

_FONT_CACHE = {}


def _font_data_uri(filename):
    if filename in _FONT_CACHE:
        return _FONT_CACHE[filename]
    path = Path(__file__).resolve().parents[1] / "static" / "fonts" / filename
    if not path.is_file():
        _logger.warning("Missing receipt font: %s", path)
        _FONT_CACHE[filename] = ""
        return ""
    raw = path.read_bytes()
    uri = "data:font/ttf;base64,%s" % base64.b64encode(raw).decode("ascii")
    _FONT_CACHE[filename] = uri
    return uri


def build_receipt_font_css():
    """Self-contained @font-face + nuclear border reset for print + PNG."""
    regular = _font_data_uri("NotoSansKhmer-Regular.ttf")
    bold = _font_data_uri("NotoSansKhmer-Bold.ttf")
    faces = []
    if regular:
        faces.append(
            "@font-face{font-family:'Noto Sans Khmer';src:url('%s') format('truetype');"
            "font-weight:400;font-style:normal;}" % regular
        )
    if bold:
        faces.append(
            "@font-face{font-family:'Noto Sans Khmer';src:url('%s') format('truetype');"
            "font-weight:700;font-style:normal;}" % bold
        )
    # Bootstrap / web.basic_layout paint borders on every table — kill them hard
    # except the products grid (.qs-items).
    reset = """
html,body{margin:0;padding:0;background:#fff;}
.o_qs_receipt,.o_qs_delivery_note{
  font-family:'Noto Sans Khmer',Arial,Helvetica,sans-serif !important;
  color:#111;
  -webkit-font-smoothing:antialiased;
  text-rendering:geometricPrecision;
  box-sizing:border-box;
  width:74mm;
  max-width:100%;
  margin:0 auto;
}
.o_qs_receipt *,.o_qs_delivery_note *{box-sizing:border-box;}
.o_qs_receipt img,.o_qs_delivery_note img{
  border:0 !important;outline:0 !important;box-shadow:none !important;
  background:transparent !important;
  image-rendering:-webkit-optimize-contrast;
}
/* Kill Bootstrap .table cell borders (wkhtmltopdf is picky — avoid :not()). */
.o_qs_receipt table,.o_qs_delivery_note table,
.o_qs_receipt .table,.o_qs_delivery_note .table{
  border:none !important;
  border-width:0 !important;
  border-style:none !important;
  border-collapse:collapse !important;
  border-spacing:0 !important;
  background:transparent !important;
  box-shadow:none !important;
}
.o_qs_receipt td,.o_qs_receipt th,
.o_qs_delivery_note td,.o_qs_delivery_note th,
.o_qs_receipt .table td,.o_qs_receipt .table th,
.o_qs_delivery_note .table td,.o_qs_delivery_note .table th,
.o_qs_receipt table > tbody > tr > td,
.o_qs_receipt table > thead > tr > th,
.o_qs_receipt table > tbody > tr > th,
.o_qs_delivery_note table > tbody > tr > td,
.o_qs_delivery_note table > thead > tr > th{
  border:0 !important;
  border-top-width:0 !important;
  border-right-width:0 !important;
  border-bottom-width:0 !important;
  border-left-width:0 !important;
  outline:none !important;
  background:transparent !important;
  box-shadow:none !important;
}
/* Products grid only — restore borders AFTER the reset above */
.o_qs_receipt table.qs-items,
.o_qs_delivery_note table.qs-items{
  width:100% !important;
  border-collapse:collapse !important;
  table-layout:fixed !important;
}
.o_qs_receipt table.qs-items > thead > tr > th,
.o_qs_receipt table.qs-items > tbody > tr > td,
.o_qs_delivery_note table.qs-items > thead > tr > th,
.o_qs_delivery_note table.qs-items > tbody > tr > td{
  border:1.25px solid #111 !important;
  border-top:1.25px solid #111 !important;
  border-right:1.25px solid #111 !important;
  border-bottom:1.25px solid #111 !important;
  border-left:1.25px solid #111 !important;
  padding:4px 3px !important;
  vertical-align:middle !important;
  word-wrap:break-word;
  background:transparent !important;
  color:#111 !important;
}
.o_qs_receipt table.qs-items > thead > tr > th{
  font-size:10px !important;
  font-weight:700 !important;
  white-space:nowrap !important;
  text-align:center !important;
}
"""
    return Markup("".join(faces) + reset)


class QsPreorderReportFonts(models.Model):
    _inherit = "qs.preorder"

    @api.model
    def get_receipt_font_css(self):
        return build_receipt_font_css()
