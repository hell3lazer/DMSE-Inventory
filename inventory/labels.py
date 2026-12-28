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
    The container_code is displayed bold and centered directly above the QR code.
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

        # QR block with bold container_code printed directly ABOVE the QR square
        is_large = preset != 'avery_l7160'
        qr_size = 31 * mm if is_large else 22.5 * mm
        qr_x = x + 2.8 * mm
        qr_y = y + (4.5 * mm if is_large else 3.2 * mm)

        code_font_size = 9.0 if is_large else 7.2
        c.setFont('Helvetica-Bold', code_font_size)
        c.drawCentredString(qr_x + qr_size / 2.0, qr_y + qr_size + 1.8 * mm, container.container_code)
        _draw_qr_matrix(c, build_qr_url(container, request=request), qr_x, qr_y, qr_size)

        text_x = qr_x + qr_size + 3.0 * mm
        max_chars = 28 if is_large else 20

        c.setFont('Helvetica-Bold', 9.0 if is_large else 7.6)
        c.drawString(text_x, y_top - (9.5 * mm if is_large else 8.0 * mm), container.item.name[:max_chars])

        c.setFont('Helvetica', 8.0 if is_large else 6.6)
        c.drawString(text_x, y_top - (15.0 * mm if is_large else 12.6 * mm), f'Lab: {container.lab.code}')

        if container.location:
            c.drawString(text_x, y_top - (20.0 * mm if is_large else 16.8 * mm), f'Loc: {container.location.code[:max_chars]}')
            exp_y = y_top - (25.0 * mm if is_large else 21.0 * mm)
        else:
            exp_y = y_top - (20.0 * mm if is_large else 16.8 * mm)

        exp_str = container.expiry_date.isoformat() if container.expiry_date else 'No expiry'
        c.drawString(text_x, exp_y, f'Exp: {exp_str}')

        profile = getattr(container.item, 'chemical_profile', None)
        if profile:
            ghs = ', '.join(profile.ghs_pictograms[:3]) if profile.ghs_pictograms else profile.hazard_level
            c.drawString(text_x, exp_y - (5.0 * mm if is_large else 4.2 * mm), f'GHS: {ghs[:max_chars]}')
            if profile.is_controlled:
                c.setFont('Helvetica-Bold', 7.2 if is_large else 6.0)
                c.drawString(text_x, exp_y - (10.0 * mm if is_large else 8.4 * mm), 'CONTROLLED')

        c.setFont('Helvetica', 7.2 if is_large else 6.0)
        c.drawString(text_x, y + (4.2 * mm if is_large else 3.0 * mm), f'{container.initial_quantity:g} {container.unit}')

    c.save()
    return buffer.getvalue()
