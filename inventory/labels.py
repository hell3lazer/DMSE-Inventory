import io
import math

import segno
from django.conf import settings
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

# Legacy preset fallback mappings (mapped into MATLAB PrintPreview.m dynamic rows/cols math)
LABEL_PRESETS = {
    'matlab_5x6': {'cols': 5, 'rows': 6, 'margin_x_mm': 12.0, 'margin_y_mm': 12.0, 'gap_x_mm': 4.0, 'gap_y_mm': 4.0},
    'avery_l7160': {'cols': 3, 'rows': 7, 'margin_x_mm': 12.0, 'margin_y_mm': 12.0, 'gap_x_mm': 4.0, 'gap_y_mm': 4.0},
    'a4_2x5': {'cols': 2, 'rows': 5, 'margin_x_mm': 12.0, 'margin_y_mm': 12.0, 'gap_x_mm': 4.0, 'gap_y_mm': 4.0},
    'a4_4x10': {'cols': 4, 'rows': 10, 'margin_x_mm': 10.0, 'margin_y_mm': 12.0, 'gap_x_mm': 3.0, 'gap_y_mm': 3.0},
    'a4_6x13': {'cols': 6, 'rows': 13, 'margin_x_mm': 8.0, 'margin_y_mm': 10.0, 'gap_x_mm': 2.0, 'gap_y_mm': 2.0},
    'a4_6x16': {'cols': 6, 'rows': 16, 'margin_x_mm': 8.0, 'margin_y_mm': 10.0, 'gap_x_mm': 2.0, 'gap_y_mm': 1.5},
}


def compute_a4_grid_layout(
    *,
    cols: int = 5,
    rows: int = 6,
    margin_x_mm: float = 12.0,
    margin_y_mm: float = 12.0,
    gap_x_mm: float = 4.0,
    gap_y_mm: float = 4.0,
    num_items: int = 1,
) -> dict:
    """
    Exact MATLAB PrintPreview.m A4 Portrait (210 x 297 mm) centered square-cell grid calculation.
    """
    page_w = 210.0
    page_h = 297.0
    cols = max(1, min(12, int(cols or 5)))
    rows = max(1, min(20, int(rows or 6)))
    margin_x_mm = max(2.0, min(40.0, float(margin_x_mm)))
    margin_y_mm = max(2.0, min(40.0, float(margin_y_mm)))
    gap_x_mm = max(0.0, min(20.0, float(gap_x_mm)))
    gap_y_mm = max(0.0, min(20.0, float(gap_y_mm)))

    max_cell_w = (page_w - 2.0 * margin_x_mm - (cols - 1) * gap_x_mm) / cols
    max_cell_h = (page_h - 2.0 * margin_y_mm - (rows - 1) * gap_y_mm) / rows
    cell_size = max(8.0, min(max_cell_w, max_cell_h))

    total_grid_w = cols * cell_size + (cols - 1) * gap_x_mm
    total_grid_h = rows * cell_size + (rows - 1) * gap_y_mm
    start_x = (page_w - total_grid_w) / 2.0
    start_y = (page_h - total_grid_h) / 2.0

    per_page = cols * rows
    total_pages = max(1, math.ceil(max(0, num_items) / per_page)) if num_items > 0 else 1

    return {
        'page_w_mm': page_w,
        'page_h_mm': page_h,
        'cols': cols,
        'rows': rows,
        'cell_size_mm': round(cell_size, 2),
        'gap_x_mm': gap_x_mm,
        'gap_y_mm': gap_y_mm,
        'start_x_mm': round(start_x, 2),
        'start_y_mm': round(start_y, 2),
        'per_page': per_page,
        'total_pages': total_pages,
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
    preset: str | None = None,
    rows: int | None = None,
    cols: int | None = None,
    margin_x_mm: float | None = None,
    margin_y_mm: float | None = None,
    gap_x_mm: float | None = None,
    gap_y_mm: float | None = None,
    start_offset: int = 0,
    show_grid: bool = False,
    request=None,
) -> bytes:
    """
    Render a multi-page A4 Portrait (210 x 297 mm) PDF using MATLAB PrintPreview.m
    centered uniform-square-cell grid math. Each label contains ONLY bold
    container_code centered directly above its tight QR matrix.
    """
    base_cfg = LABEL_PRESETS.get(preset or 'matlab_5x6', LABEL_PRESETS['matlab_5x6'])
    eff_cols = cols if cols is not None else base_cfg['cols']
    eff_rows = rows if rows is not None else base_cfg['rows']
    eff_mx = margin_x_mm if margin_x_mm is not None else base_cfg['margin_x_mm']
    eff_my = margin_y_mm if margin_y_mm is not None else base_cfg['margin_y_mm']
    eff_gx = gap_x_mm if gap_x_mm is not None else base_cfg['gap_x_mm']
    eff_gy = gap_y_mm if gap_y_mm is not None else base_cfg['gap_y_mm']

    layout = compute_a4_grid_layout(
        cols=eff_cols,
        rows=eff_rows,
        margin_x_mm=eff_mx,
        margin_y_mm=eff_my,
        gap_x_mm=eff_gx,
        gap_y_mm=eff_gy,
        num_items=len(containers),
    )

    c_cols = layout['cols']
    c_rows = layout['rows']
    per_page = layout['per_page']
    cell_size = layout['cell_size_mm'] * mm
    gap_x = layout['gap_x_mm'] * mm
    gap_y = layout['gap_y_mm'] * mm
    start_x = layout['start_x_mm'] * mm
    start_y = layout['start_y_mm'] * mm

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)

    offset = max(0, int(start_offset or 0))

    # Proportional font & gap scaling from cell size (matching Generator_v1.m + PrintPreview.m look)
    code_font_size = max(4.2, min(11.0, layout['cell_size_mm'] * 0.21))
    text_gap = max(0.7, min(2.4, layout['cell_size_mm'] * 0.045)) * mm
    top_pad = max(0.5, min(2.0, layout['cell_size_mm'] * 0.035)) * mm
    qr_size = max(6.0 * mm, cell_size - code_font_size - text_gap - top_pad)

    for idx, container in enumerate(containers):
        slot_index = offset + idx
        if idx > 0 and slot_index % per_page == 0:
            c.showPage()
        slot_on_page = slot_index % per_page
        col = slot_on_page % c_cols
        row = slot_on_page // c_cols

        left = start_x + col * (cell_size + gap_x)
        bottom = start_y + (c_rows - 1 - row) * (cell_size + gap_y)

        if show_grid:
            c.saveState()
            c.setStrokeColorRGB(0.85, 0.85, 0.85)
            c.setLineWidth(0.35)
            c.rect(left, bottom, cell_size, cell_size, stroke=1, fill=0)
            c.restoreState()

        qr_x = left + (cell_size - qr_size) / 2.0
        qr_y = bottom
        code_y = qr_y + qr_size + text_gap

        c.setFont('Helvetica-Bold', code_font_size)
        c.drawCentredString(left + cell_size / 2.0, code_y, container.container_code)
        _draw_qr_matrix(c, build_qr_url(container, request=request), qr_x, qr_y, qr_size)

    c.save()
    return buffer.getvalue()
