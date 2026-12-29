import datetime
import io
from decimal import Decimal

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from inventory.models import ChemicalProfile, Container, Item, LedgerEntry
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def _make_xlsx_bytes(headers: list[str], rows: list[list], sheet_name: str = 'Containers') -> io.BytesIO:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = 'test.xlsx'
    return buf


@pytest.fixture
def env(db):
    admin = User.objects.create_superuser(username='sysadmin_t', email='admin@uom.lk', password='Password123!')
    admin.is_sys_admin = True
    admin.save()

    chemist = User.objects.create_user(username='chem_t', email='chem@uom.lk', password='Password123!', is_chemist=True)
    student = User.objects.create_user(username='stud_t', email='stud@uom.lk', password='Password123!', is_student=True)

    lab_a = Lab.objects.create(code='DMSE-ANA', name='Analytical Lab')
    lab_b = Lab.objects.create(code='DMSE-POL', name='Polymer Lab')
    cab = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    loc_a = Location.objects.create(lab=lab_a, cabinet_type=cab, code='ANA-01', name='Cabinet A1')
    loc_b = Location.objects.create(lab=lab_b, cabinet_type=cab, code='POL-01', name='Cabinet P1')

    to_user = User.objects.create_user(username='to_a', email='toa@uom.lk', password='Password123!')
    LabRole.objects.create(user=to_user, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)

    item = Item.objects.create(name='Acetone AR', item_type=Item.TYPE_CHEMICAL, category='Solvent', default_unit='mL')
    ChemicalProfile.objects.create(item=item, cas_number='67-64-1', formula='C3H6O', hazard_level='medium')

    return {
        'admin': admin,
        'chemist': chemist,
        'student': student,
        'to_a': to_user,
        'lab_a': lab_a,
        'lab_b': lab_b,
        'cab': cab,
        'loc_a': loc_a,
        'loc_b': loc_b,
        'item': item,
    }


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_preprint_unassigned_qr_and_minimal_pdf_presets(env):
    cli = _client(env['chemist'])

    # Pre-print 5 unassigned blank QR stickers on 4x10 high-density preset
    resp = cli.post(
        '/api/containers/preprint-batch/',
        {'count': 5, 'prefix': 'DMSE-CH', 'preset': 'a4_4x10', 'start_offset': 2},
        format='json',
    )
    assert resp.status_code == 200
    assert resp['Content-Type'] == 'application/pdf'
    assert resp.content.startswith(b'%PDF-')
    codes = resp['X-Created-Codes'].split(',')
    assert len(codes) == 5
    assert len(set(codes)) == 5

    # Verify DB records are unassigned and have null item/lab
    qs = Container.objects.filter(container_code__in=codes).order_by('container_code')
    assert qs.count() == 5
    for c in qs:
        assert c.status == Container.STATUS_UNASSIGNED
        assert c.item_id is None
        assert c.lab_id is None
        assert c.qr_token == c.container_code

    # Verify other presets also work cleanly for unassigned stickers
    for preset in ('avery_l7160', 'a4_2x5', 'a4_4x10'):
        r_pdf = cli.post(
            '/api/containers/labels/pdf/',
            {'container_ids': [qs[0].id], 'preset': preset, 'start_offset': 0},
            format='json',
        )
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b'%PDF-')

    # Verify unassigned container resolves via /q/<code> and blocks student usage logs
    first = qs[0]
    r_res = _client(env['student']).get(f'/api/containers/resolve/{first.container_code}/')
    assert r_res.status_code == 200
    assert r_res.data['status'] == 'unassigned'
    assert r_res.data['is_unassigned'] is True

    r_use = _client(env['student']).post(
        '/api/usage-logs/',
        {'container': first.id, 'amount': '10', 'unit': 'mL', 'purpose': 'test'},
        format='json',
    )
    assert r_use.status_code == 400

    # Assign chemical + manufacturer_sku to the pre-printed bottle
    r_assign = cli.post(
        f'/api/containers/{first.id}/assign/',
        {
            'item': env['item'].id,
            'lab': env['lab_a'].id,
            'location': env['loc_a'].id,
            'initial_quantity': '2500',
            'unit': 'mL',
            'manufacturer_sku': 'SIG-179124-2.5L',
            'lot_number': 'LOT-88',
        },
        format='json',
    )
    assert r_assign.status_code == 200
    assert r_assign.data['status'] == 'active'
    assert r_assign.data['container_code'] == first.container_code
    assert r_assign.data['qr_token'] == first.container_code
    assert r_assign.data['manufacturer_sku'] == 'SIG-179124-2.5L'
    assert LedgerEntry.objects.filter(container=first, entry_type=LedgerEntry.ENTRY_RECEIVE).count() == 1


@pytest.mark.django_db
def test_minimal_label_pdf_contains_only_container_code(env, monkeypatch):
    from reportlab.pdfgen import canvas as rl_canvas

    drawn_texts = []
    orig_draw_str = rl_canvas.Canvas.drawString
    orig_draw_cent = rl_canvas.Canvas.drawCentredString

    def spy_draw_str(self, x, y, text, *args, **kwargs):
        drawn_texts.append(('left', x, y, str(text)))
        return orig_draw_str(self, x, y, text, *args, **kwargs)

    def spy_draw_cent(self, x, y, text, *args, **kwargs):
        drawn_texts.append(('center', x, y, str(text)))
        return orig_draw_cent(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(rl_canvas.Canvas, 'drawString', spy_draw_str)
    monkeypatch.setattr(rl_canvas.Canvas, 'drawCentredString', spy_draw_cent)

    cli = _client(env['chemist'])
    c = Container.objects.create(
        item=env['item'],
        lab=env['lab_a'],
        location=env['loc_a'],
        initial_quantity=Decimal('1000'),
        current_quantity=Decimal('1000'),
        unit='mL',
        expiry_date=datetime.date(2028, 5, 1),
    )

    r = cli.post(
        '/api/containers/labels/pdf/',
        {'container_ids': [c.id], 'preset': 'avery_l7160'},
        format='json',
    )
    assert r.status_code == 200
    assert r.content.startswith(b'%PDF-')
    assert len(drawn_texts) == 1
    assert drawn_texts[0][0] == 'center'
    assert drawn_texts[0][3] == c.container_code


@pytest.mark.django_db
def test_import_blank_codes_with_copied_qr_url_generates_distinct_codes(env):
    cli = _client(env['chemist'])
    existing = Container.objects.create(
        item=env['item'],
        lab=env['lab_a'],
        location=env['loc_a'],
        initial_quantity=Decimal('500'),
        current_quantity=Decimal('500'),
        unit='mL',
        manufacturer_sku='EXISTING-SKU',
    )
    copied_url = f'https://10.8.228.252/q/{existing.container_code}'

    headers = [
        'id', 'lab_code', 'location_code', 'item_name', 'sku', 'cas_number',
        'container_code', 'lot_number', 'manufacturer_sku', 'initial_quantity', 'unit', 'qr_url',
    ]
    rows = [
        ['', 'DMSE-ANA', 'ANA-01', 'Ethanol', '', '64-17-5', '', 'L1', 'MFR-001', '1000', 'mL', copied_url],
        ['', 'DMSE-ANA', 'ANA-01', 'Methanol', '', '67-56-1', '', 'L2', 'MFR-002', '2000', 'mL', copied_url],
        ['', 'DMSE-ANA', 'ANA-01', 'Hexane', '', '110-54-3', '', 'L3', 'MFR-003', '500', 'mL', ''],
    ]
    upload = _make_xlsx_bytes(headers, rows)
    resp = cli.post('/api/data-exchange/import/?entity=containers&existing_mode=merge', {'file': upload}, format='multipart')
    assert resp.status_code == 201, resp.data
    assert resp.data['imported_count'] == 3
    assert resp.data['updated_count'] == 0
    created_codes = resp.data['created_containers']
    assert len(created_codes) == 3
    assert len(set(created_codes)) == 3
    assert existing.container_code not in created_codes
    assert any('copied qr_url' in w['warning'].lower() for w in resp.data['warnings'])

    # Verify existing bottle was NOT overwritten
    existing.refresh_from_db()
    assert existing.manufacturer_sku == 'EXISTING-SKU'
    assert existing.current_quantity == Decimal('500')


@pytest.mark.django_db
def test_import_assigns_unassigned_qr_and_preserves_manufacturer_sku(env):
    cli = _client(env['chemist'])
    r_pre = cli.post('/api/containers/preprint-batch/?output=json', {'count': 1}, format='json')
    code = r_pre.data['containers'][0]['container_code']

    headers = ['lab_code', 'location_code', 'item_name', 'container_code', 'manufacturer_sku', 'initial_quantity', 'unit']
    rows = [['DMSE-ANA', 'ANA-01', 'Acetone AR', code, 'ACROS-40010', '1500', 'mL']]
    resp = cli.post(
        '/api/data-exchange/import/?entity=containers&existing_mode=merge',
        {'file': _make_xlsx_bytes(headers, rows)},
        format='multipart',
    )
    assert resp.status_code == 201, resp.data
    assert resp.data['updated_count'] == 1
    c = Container.objects.get(container_code=code)
    assert c.status == Container.STATUS_ACTIVE
    assert c.item_id == env['item'].id
    assert c.manufacturer_sku == 'ACROS-40010'
    assert c.current_quantity == Decimal('1500')


@pytest.mark.django_db
def test_import_pipeline_audit_safeguards(env):
    cli = _client(env['admin'])

    # 1. CAS Excel date corruption rejected
    bad_cas_file = _make_xlsx_bytes(
        ['lab_code', 'item_name', 'cas_number', 'initial_quantity', 'unit'],
        [
            ['DMSE-ANA', 'DCM', datetime.datetime(1975, 9, 2, 0, 0), '500', 'mL'],
            ['DMSE-ANA', 'DMF', '1968-12-02 00:00:00', '500', 'mL'],
        ],
    )
    r_cas = cli.post('/api/data-exchange/import/?entity=containers', {'file': bad_cas_file}, format='multipart')
    assert r_cas.status_code == 200
    assert r_cas.data['error_count'] == 2
    assert 'excel' in r_cas.data['errors'][0]['error'].lower()

    # 2. Cross-lab location mismatch names actual owning lab
    mismatch_file = _make_xlsx_bytes(
        ['lab_code', 'location_code', 'item_name', 'initial_quantity', 'unit'],
        [['DMSE-ANA', 'POL-01', 'Acetone AR', '100', 'mL']],
    )
    r_mis = cli.post('/api/data-exchange/import/?entity=containers', {'file': mismatch_file}, format='multipart')
    assert r_mis.status_code == 200
    assert r_mis.data['error_count'] == 1
    assert 'DMSE-POL' in r_mis.data['errors'][0]['error']

    # 3. Intra-file duplicate container_code rejected
    dup_file = _make_xlsx_bytes(
        ['lab_code', 'item_name', 'container_code', 'initial_quantity', 'unit'],
        [
            ['DMSE-ANA', 'Acetone AR', 'DMSE-CH-900001', '100', 'mL'],
            ['DMSE-ANA', 'Acetone AR', 'DMSE-CH-900001', '200', 'mL'],
        ],
    )
    r_dup = cli.post('/api/data-exchange/import/?entity=containers', {'file': dup_file}, format='multipart')
    assert r_dup.status_code == 200
    assert r_dup.data['error_count'] == 1
    assert 'duplicate' in r_dup.data['errors'][0]['error'].lower()

    # 4. Unknown header warning surfaced cleanly
    warn_file = _make_xlsx_bytes(
        ['lab_code', 'item_name', 'initial_quantity', 'unit', 'typo_col'],
        [['DMSE-ANA', 'Acetone AR', '100', 'mL', 'abc']],
    )
    r_warn = cli.post('/api/data-exchange/import/?entity=containers&dry_run=true', {'file': warn_file}, format='multipart')
    assert r_warn.status_code == 200
    assert r_warn.data['error_count'] == 0
    assert any('typo_col' in w['warning'] for w in r_warn.data['warnings'])

    # 5. Location cannot be moved to another lab while containers reside in it
    Container.objects.create(
        item=env['item'],
        lab=env['lab_a'],
        location=env['loc_a'],
        initial_quantity=Decimal('100'),
        current_quantity=Decimal('100'),
        unit='mL',
    )
    r_loc = cli.patch(f'/api/locations/{env["loc_a"].id}/', {'lab': env['lab_b'].id}, format='json')
    assert r_loc.status_code == 400


@pytest.mark.django_db
def test_schema_clarity_metadata_and_xlsx_template(env):
    cli = _client(env['admin'])
    r_ent = cli.get('/api/data-exchange/entities/')
    assert r_ent.status_code == 200
    cont_ent = next(e for e in r_ent.data['entities'] if e['key'] == 'containers')
    assert 'lab_code' in cont_ent['required_headers']
    assert 'container_code' in cont_ent['auto_headers']
    assert 'manufacturer_sku' in cont_ent['optional_headers']

    r_tpl = cli.get('/api/data-exchange/template/?entity=containers&output=xlsx')
    assert r_tpl.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_tpl.content))
    assert 'Schema & Instructions' in wb.sheetnames
    ws = wb['Containers']
    headers = [c.value for c in ws[1]]
    assert 'manufacturer_sku' in headers
    cas_col = openpyxl.utils.get_column_letter(headers.index('cas_number') + 1)
    assert ws.column_dimensions[cas_col].number_format == '@'
