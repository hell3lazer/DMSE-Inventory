import io

import segno
from django.conf import settings
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.graphics import renderPDF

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
}


def build_qr_url(qr_token: str, request=None) -> str:
    configured = (getattr(settings, 'PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    if configured:
        return f'{configured}/q/{qr_token}'
    if request is not None:
        return request.build_absolute_uri(f'/q/{qr_token}')
    return f'http://localhost:8000/q/{qr_token}'


def render_container_qr_svg(qr_token: str, request=None) -> bytes:
    """Render an on-screen SVG QR code pointing to the bottle card URL."""
    qr = segno.make(build_qr_url(qr_token, request=request), error='M')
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
    """Render an A4 sticker-sheet PDF of bottle QR labels with optional start_offset."""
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

        qr_size = min(label_h - 6 * mm, 24 * mm)
        qr_x = x + 2.5 * mm
        qr_y = y + (label_h - qr_size) / 2.0
        _draw_qr_matrix(c, build_qr_url(container.qr_token, request=request), qr_x, qr_y, qr_size)

        text_x = qr_x + qr_size + 2.5 * mm
        max_chars = 22 if preset == 'avery_l7160' else 32

        c.setFont('Helvetica-Bold', 8.5)
        c.drawString(text_x, y_top - 5.5 * mm, container.container_code[:max_chars])

        c.setFont('Helvetica-Bold', 7.5)
        c.drawString(text_x, y_top - 10.5 * mm, container.item.name[:max_chars])

        c.setFont('Helvetica', 6.8)
        c.drawString(text_x, y_top - 15.0 * mm, f'Lab: {container.lab.code}')

        exp_str = container.expiry_date.isoformat() if container.expiry_date else 'No expiry'
        c.drawString(text_x, y_top - 19.2 * mm, f'Exp: {exp_str}')

        profile = getattr(container.item, 'chemical_profile', None)
        if profile:
            ghs = ', '.join(profile.ghs_pictograms[:3]) if profile.ghs_pictograms else profile.hazard_level
            c.drawString(text_x, y_top - 23.4 * mm, f'GHS: {ghs[:max_chars]}')
            if profile.is_controlled:
                c.setFont('Helvetica-Bold', 6.5)
                c.drawString(text_x, y_top - 27.6 * mm, 'CONTROLLED SUBSTANCE')

        c.setFont('Helvetica', 6.0)
        c.drawString(text_x, y + 2.5 * mm, f'{container.initial_quantity:g} {container.unit} | v{container.qr_version}')

    c.save()
    return buffer.getvalue()
