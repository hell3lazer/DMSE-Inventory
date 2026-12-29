import io

import segno
from django.conf import settings
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

LABEL_PRESETS = {
    # Avery L7160: 21 labels per A4 sheet (3 columns x 7 rows), 63.5mm x 38.1mm
    'avery_l7160': {
        'cols': 3,
        'rows': 7,
        'label_w_mm': 63.5,
        'label_h_mm': 38.1,
        'margin_left_mm': 7.2,
        'margin_top_mm': 15.1,
        'gap_x_mm': 2.5,
        'gap_y_mm': 0.0,
    },
    # Larger 2x5 sheet (10 labels per A4 sheet) for bigger reagent bottles
    'a4_2x5': {
        'cols': 2,
        'rows': 5,
        'label_w_mm': 95.0,
        'label_h_mm': 52.0,
        'margin_left_mm': 8.0,
        'margin_top_mm': 14.0,
        'gap_x_mm': 4.0,
        'gap_y_mm': 2.5,
    },
    # High-density 4x10 sheet (40 labels per A4 sheet) for small vials and reagent bottles
    'a4_4x10': {
        'cols': 4,
        'rows': 10,
        'label_w_mm': 48.5,
        'label_h_mm': 25.4,
        'margin_left_mm': 8.0,
        'margin_top_mm': 21.5,
        'gap_x_mm': 0.0,
        'gap_y_mm': 0.0,
    },
    # Mini 6x13 sheet (78 labels per A4 sheet, 31.0 x 21.0 mm)
    'a4_6x13': {
        'cols': 6,
        'rows': 13,
        'label_w_mm': 31.0,
        'label_h_mm': 21.0,
        'margin_left_mm': 8.25,
        'margin_top_mm': 12.0,
        'gap_x_mm': 1.5,
        'gap_y_mm': 0.0,
    },
    # Micro 6x16 sheet (96 labels per A4 sheet, 30.0 x 16.5 mm)
    'a4_6x16': {
        'cols': 6,
        'rows': 16,
        'label_w_mm': 30.0,
        'label_h_mm': 16.5,
        'margin_left_mm': 10.0,
        'margin_top_mm': 16.5,
        'gap_x_mm': 2.0,
        'gap_y_mm': 0.0,
    },
}


def build_qr_url(container_or_token, request=None) -> str:
    """
    Build the canonical QR URL bound to container_code: <BASE_URL>/q/<container_code>.
    If a Container has a preserved custom_qr_url from import, return that verbatim.
    """
    if hasattr(container_or_token, 'container_code'):
        custom = (getattr(container_or_token, 'custom_qr_url', '') or '').strip()
        if custom:
            return custom
        code_or_token = container_or_token.container_code or container_or_token.qr_token
    else:
        code_or_token = str(container_or_token or '').strip()

    configured = (getattr(settings, 'PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    if configured:
        return f'{configured}/q/{code_or_token}'
    if request is not None:
        return request.build_absolute_uri(f'/q/{code_or_token}')
    return f'http://localhost:8000/q/{code_or_token}'


def render_container_qr_svg(container_or_token, request=None) -> bytes:
    """Render an on-screen SVG QR code pointing to the bottle card URL."""
    qr = segno.make(build_qr_url(container_or_token, request=request), error='M')
    buf = io.BytesIO()
    qr.save(buf, kind='svg', scale=5, border=2, xmldecl=False)
    return buf.getvalue()


def _draw_qr_matrix(c: canvas.Canvas, payload: str, x: float, y: float, size_pts: float):
    qr = segno.make(payload, error='M')
    matrix = qr.matrix
    n = len(matrix)
    cell = size_pts / n
    c.saveState()
    c.setFillColorRGB(0, 0, 0)
    for r_idx, row in enumerate(matrix):
        for c_idx, dark in enumerate(row):
            if dark:
                rx = x + c_idx * cell
                ry = y + size_pts - (r_idx + 1) * cell
                c.rect(rx, ry, cell, cell, stroke=0, fill=1)
    c.restoreState()


def render_container_labels_pdf(
    containers,
    *,
    preset: str = 'avery_l7160',
    start_offset: int = 0,
    show_grid: bool = True,
    request=None,
) -> bytes:
    """
    Render an A4 sticker-sheet PDF of bottle QR labels.
    Each label strictly contains ONLY the bold container_code centered directly above the QR code.
    """
    cfg = LABEL_PRESETS.get(preset, LABEL_PRESETS['avery_l7160'])
    cols = cfg['cols']
    rows = cfg['rows']
    per_page = cols * rows
    label_w = cfg['label_w_mm'] * mm
    label_h = cfg['label_h_mm'] * mm
    margin_left = cfg['margin_left_mm'] * mm
    margin_top = cfg['margin_top_mm'] * mm
    gap_x = cfg['gap_x_mm'] * mm
    gap_y = cfg['gap_y_mm'] * mm

    page_w, page_h = A4
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)

    offset = max(0, int(start_offset))

    for idx, container in enumerate(containers):
        slot_index = offset + idx
        if idx > 0 and slot_index % per_page == 0:
            c.showPage()
        slot_on_page = slot_index % per_page
        col = slot_on_page % cols
        row = slot_on_page // cols

        x = margin_left + col * (label_w + gap_x)
        y_top = page_h - margin_top - row * (label_h + gap_y)
        y = y_top - label_h

        if show_grid:
            c.saveState()
            c.setStrokeColorRGB(0.82, 0.82, 0.82)
            c.setLineWidth(0.4)
            c.roundRect(x, y, label_w, label_h, 1.5 * mm)
            c.restoreState()

        # Strictly render ONLY the bold container_code centered directly above the QR square
        if preset == 'a4_2x5':
            code_font_size = 11.5
            text_gap = 2.6 * mm
            pad_v = 3.5 * mm
            pad_h = 3.5 * mm
        elif preset == 'a4_4x10':
            code_font_size = 7.2
            text_gap = 1.4 * mm
            pad_v = 1.8 * mm
            pad_h = 1.8 * mm
        elif preset == 'a4_6x13':
            code_font_size = 5.4
            text_gap = 1.0 * mm
            pad_v = 1.3 * mm
            pad_h = 1.3 * mm
        elif preset == 'a4_6x16':
            code_font_size = 4.9
            text_gap = 0.8 * mm
            pad_v = 1.0 * mm
            pad_h = 1.0 * mm
        else:  # avery_l7160
            code_font_size = 9.0
            text_gap = 2.0 * mm
            pad_v = 2.6 * mm
            pad_h = 2.6 * mm

        max_qr_h = label_h - (2 * pad_v) - code_font_size - text_gap
        max_qr_w = label_w - (2 * pad_h)
        qr_size = max(9.5 * mm, min(max_qr_h, max_qr_w))
        block_h = qr_size + text_gap + code_font_size
        block_bottom = y + (label_h - block_h) / 2.0

        qr_x = x + (label_w - qr_size) / 2.0
        qr_y = block_bottom
        code_y = qr_y + qr_size + text_gap

        c.setFont('Helvetica-Bold', code_font_size)
        c.drawCentredString(x + label_w / 2.0, code_y, container.container_code)
        _draw_qr_matrix(c, build_qr_url(container, request=request), qr_x, qr_y, qr_size)

    c.save()
    return buffer.getvalue()
