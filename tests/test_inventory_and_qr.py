import io
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Sum
from rest_framework.test import APIClient

from accounts.models import LabRole
from inventory.models import (
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
)
from inventory.services import convert_quantity
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def auth_client(user) -> APIClient:
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def env(db):
    lab_a = Lab.objects.create(code='LAB-A', name='Synthesis Lab')
    lab_b = Lab.objects.create(code='LAB-B', name='Testing Lab')
    cab_flam = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    cab_acid = CabinetType.objects.create(code='ACID', name='Acid Cabinet')
    loc_a_flam = Location.objects.create(lab=lab_a, cabinet_type=cab_flam, code='F-1', name='Flammables 1')
    loc_a_acid = Location.objects.create(lab=lab_a, cabinet_type=cab_acid, code='A-1', name='Acids 1')
    loc_b_flam = Location.objects.create(lab=lab_b, cabinet_type=cab_flam, code='F-2', name='Flammables 2')

    sg_flam = StorageGroup.objects.create(code='FLAM', name='Flammables')
    StorageCompatibilityRule.objects.create(
        storage_group=sg_flam,
        cabinet_type=cab_acid,
        rule_mode=StorageCompatibilityRule.MODE_BLOCK,
        note='Never store flammables in acid cabinet',
    )

    chemist = User.objects.create_user('chem', 'chem@uni.edu', 'StrongPass123!', is_chemist=True)
    to_a = User.objects.create_user('to_a', 'toa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=to_a, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)
    la_a = User.objects.create_user('la_a', 'laa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=la_a, lab=lab_a, role=LabRole.ROLE_LAB_ATTENDANT)
    student = User.objects.create_user('stud', 'stud@uni.edu', 'StrongPass123!', is_student=True)
    academic = User.objects.create_user('acad', 'acad@uni.edu', 'StrongPass123!', is_academic_staff=True)

    return {
        'lab_a': lab_a,
        'lab_b': lab_b,
        'loc_a_flam': loc_a_flam,
        'loc_a_acid': loc_a_acid,
        'loc_b_flam': loc_b_flam,
        'sg_flam': sg_flam,
        'chemist': chemist,
        'to_a': to_a,
        'la_a': la_a,
        'student': student,
        'academic': academic,
    }


@pytest.mark.django_db
def test_unit_conversion_with_density():
    assert convert_quantity(Decimal('2.5'), 'L', 'mL') == Decimal('2500.0000')
    assert convert_quantity(Decimal('500'), 'mg', 'g') == Decimal('0.5000')
    # 100 mL of ethanol (0.789 g/mL) = 78.9 g
    assert convert_quantity(Decimal('100'), 'mL', 'g', Decimal('0.789')) == Decimal('78.9000')


@pytest.mark.django_db
def test_item_receive_transfer_adjust_dispose_and_ledger_invariant(env):
    chem_c = auth_client(env['chemist'])
    la_c = auth_client(env['la_a'])
    to_c = auth_client(env['to_a'])
    stud_c = auth_client(env['student'])
    acad_c = auth_client(env['academic'])

    # Only Chemist can create chemical items
    assert to_c.post('/api/items/', {'name': 'Ethanol', 'item_type': 'chemical'}, format='json').status_code == 403
    item_resp = chem_c.post('/api/items/', {
        'name': 'Ethanol',
        'item_type': 'chemical',
        'category': 'Solvent',
        'default_unit': 'mL',
        'reorder_level': '500',
        'chemical_profile': {
            'cas_number': '64-17-5',
            'formula': 'C2H5OH',
            'density_g_per_ml': '0.789',
            'hazard_level': 'medium',
            'ghs_pictograms': ['flammable'],
            'storage_group': env['sg_flam'].id,
        },
    }, format='json')
    assert item_resp.status_code == 201
    item_id = item_resp.data['id']

    # Blocked storage placement: Ethanol (FLAM) into Acid Cabinet
    bad_recv = la_c.post('/api/containers/', {
        'item': item_id,
        'lab': env['lab_a'].id,
        'location': env['loc_a_acid'].id,
        'initial_quantity': '2500',
        'unit': 'mL',
    }, format='json')
    assert bad_recv.status_code == 400

    # Valid receive in Lab A Flammables by Lab Attendant
    recv = la_c.post('/api/containers/', {
        'item': item_id,
        'lab': env['lab_a'].id,
        'location': env['loc_a_flam'].id,
        'initial_quantity': '2500',
        'unit': 'mL',
        'lot_number': 'LOT-E1',
    }, format='json')
    assert recv.status_code == 201
    cid = recv.data['id']
    assert recv.data['container_code'].startswith('DMSE-CH-')

    # Academic Staff cannot write
    assert acad_c.post('/api/containers/', {
        'item': item_id, 'lab': env['lab_a'].id, 'initial_quantity': '100', 'unit': 'mL'
    }, format='json').status_code == 403

    # Lab Attendant cannot adjust or dispose, Technical Officer (own lab) can
    assert la_c.post(f'/api/containers/{cid}/adjust/', {'new_quantity': '2400'}, format='json').status_code == 403
    adj = to_c.post(f'/api/containers/{cid}/adjust/', {'new_quantity': '2400', 'note': 'Evaporation loss'}, format='json')
    assert adj.status_code == 200
    assert Decimal(adj.data['current_quantity']) == Decimal('2400.0000')

    # Ledger invariant: sum(delta) == current_quantity
    container = Container.objects.get(pk=cid)
    ledger_sum = container.ledger_entries.aggregate(total=Sum('delta_quantity'))['total']
    assert ledger_sum == container.current_quantity

    # LedgerEntry is strictly append-only
    entry = container.ledger_entries.first()
    with pytest.raises(ValueError):
        entry.note = 'tampered'
        entry.save()
    with pytest.raises(ValueError):
        entry.delete()

    # Students cannot view full ledger; Academic Staff can
    assert stud_c.get('/api/ledger/').json()['count'] == 0
    assert acad_c.get('/api/ledger/').json()['count'] >= 2

    # Dispose
    disp = to_c.post(f'/api/containers/{cid}/dispose/', {'note': 'Expired'}, format='json')
    assert disp.status_code == 200
    assert disp.data['status'] == 'disposed'
    assert Decimal(disp.data['current_quantity']) == Decimal('0.0000')


@pytest.mark.django_db
def test_qr_labels_pdf_svg_permissions_and_rotate(env):
    chem_c = auth_client(env['chemist'])
    to_c = auth_client(env['to_a'])
    la_c = auth_client(env['la_a'])
    stud_c = auth_client(env['student'])
    sys_admin = User.objects.create_user('sys_qr', 'sysqr@uni.edu', 'StrongPass123!', is_sys_admin=True)
    sys_c = auth_client(sys_admin)

    item = Item.objects.create(name='Acetone', item_type='chemical', default_unit='mL')
    recv = chem_c.post('/api/containers/', {
        'item': item.id,
        'lab': env['lab_a'].id,
        'location': env['loc_a_flam'].id,
        'initial_quantity': '1000',
        'unit': 'mL',
    }, format='json')
    cid = recv.data['id']
    old_token = recv.data['qr_token']
    code = recv.data['container_code']

    recv_b = chem_c.post('/api/containers/', {
        'item': item.id,
        'lab': env['lab_b'].id,
        'location': env['loc_b_flam'].id,
        'initial_quantity': '500',
        'unit': 'mL',
    }, format='json')
    cid_b = recv_b.data['id']

    # Student can resolve QR token, container_code, and view SVG QR on screen
    assert stud_c.get(f'/api/containers/resolve/{old_token}/').status_code == 200
    assert stud_c.get(f'/api/containers/resolve-code/?code={code}').status_code == 200
    svg_resp = stud_c.get(f'/api/containers/{cid}/qr-svg/')
    assert svg_resp.status_code == 200
    assert svg_resp['Content-Type'] == 'image/svg+xml'
    assert b'<svg' in svg_resp.content

    # Lab Attendant & Student cannot print QR PDF; TO can print own lab (Lab A), blocked for Lab B
    assert stud_c.post('/api/containers/labels/pdf/', {'container_ids': [cid]}, format='json').status_code == 403
    assert la_c.post('/api/containers/labels/pdf/', {'container_ids': [cid]}, format='json').status_code == 403
    assert to_c.post('/api/containers/labels/pdf/', {'container_ids': [cid]}, format='json').status_code == 200
    assert to_c.post('/api/containers/labels/pdf/', {'container_ids': [cid_b]}, format='json').status_code == 403
    assert sys_c.post('/api/containers/labels/pdf/', {'container_ids': [cid, cid_b]}, format='json').status_code == 200

    pdf_resp = chem_c.post('/api/containers/labels/pdf/', {
        'container_ids': [cid],
        'preset': 'avery_l7160',
        'start_offset': 3,
    }, format='json')
    assert pdf_resp.status_code == 200
    assert pdf_resp['Content-Type'] == 'application/pdf'
    assert pdf_resp.content.startswith(b'%PDF')

    # TO cannot rotate/void QR; Chemist & Sys Admin can
    assert to_c.post(f'/api/containers/{cid}/rotate-qr/', {'reason': 'Test'}, format='json').status_code == 403
    rot = chem_c.post(f'/api/containers/{cid}/rotate-qr/', {'reason': 'Damaged label'}, format='json')
    assert rot.status_code == 200
    new_token = rot.data['qr_token']
    assert new_token != old_token
    assert rot.data['qr_version'] == 2
    assert stud_c.get(f'/api/containers/resolve/{old_token}/').status_code == 404
    assert stud_c.get(f'/api/containers/resolve/{new_token}/').status_code == 200


@pytest.mark.django_db
def test_inventory_excel_and_csv_import(env):
    to_c = auth_client(env['to_a'])
    chem_c = auth_client(env['chemist'])

    tpl = to_c.get('/api/inventory/import/template/')
    assert tpl.status_code == 200
    assert 'spreadsheetml' in tpl['Content-Type']

    # TO for Lab A cannot import into Lab B
    csv_bad_lab = (
        'lab_code,location_code,item_name,cas_number,initial_quantity,unit\n'
        'LAB-B,F-2,Methanol,67-56-1,1000,mL\n'
    )
    bad_resp = to_c.post(
        '/api/inventory/import/?dry_run=true',
        {'file': io.BytesIO(csv_bad_lab.encode('utf-8')), 'filename': 'bad.csv'},
        format='multipart',
    )
    assert bad_resp.status_code == 200
    assert bad_resp.data['error_count'] == 1

    # Chemist can import into both labs cleanly
    csv_good = (
        'lab_code,location_code,item_name,cas_number,formula,category,hazard_level,ghs_pictograms,is_controlled,initial_quantity,unit,expiry_date\n'
        'LAB-A,F-1,Methanol,67-56-1,CH3OH,Solvent,high,"flammable,toxic",false,1000,mL,2027-12-31\n'
        'LAB-B,F-2,Potassium Cyanide,151-50-8,KCN,Salt,extreme,toxic,true,250,g,2028-06-30\n'
    )
    dry = chem_c.post(
        '/api/inventory/import/?dry_run=true',
        {'file': io.BytesIO(csv_good.encode('utf-8'))},
        format='multipart',
    )
    assert dry.status_code == 200
    assert dry.data['valid_count'] == 2
    assert dry.data['error_count'] == 0

    real = chem_c.post(
        '/api/inventory/import/',
        {'file': io.BytesIO(csv_good.encode('utf-8'))},
        format='multipart',
    )
    assert real.status_code == 201
    assert real.data['imported_count'] == 2
    assert Container.objects.count() == 2
    assert LedgerEntry.objects.filter(entry_type=LedgerEntry.ENTRY_RECEIVE).count() == 2

    # CSV template also downloads cleanly
    tpl_csv = to_c.get('/api/inventory/import/template/?output=csv')
    assert tpl_csv.status_code == 200
    assert b'lab_code,location_code,item_name' in tpl_csv.content

    # Round-trip bulk export (xlsx & csv) + full backup multi-sheet xlsx
    import openpyxl
    from inventory.importer import TEMPLATE_HEADERS

    exp_xlsx = chem_c.get('/api/inventory/export/?mode=roundtrip&output=xlsx')
    assert exp_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(exp_xlsx.content))
    ws = wb.active
    exported_headers = [cell.value for cell in ws[1]]
    assert exported_headers == TEMPLATE_HEADERS
    assert ws.max_row == 3

    exp_csv = chem_c.get('/api/inventory/export/?mode=roundtrip&output=csv')
    assert exp_csv.status_code == 200
    assert b'Methanol' in exp_csv.content

    # TO can export own lab, blocked on Lab B
    assert to_c.get(f"/api/inventory/export/?lab={env['lab_a'].id}&output=csv").status_code == 200
    assert to_c.get(f"/api/inventory/export/?lab={env['lab_b'].id}&output=csv").status_code == 403

    # Re-importing the exported .xlsx with existing_mode=skip succeeds with 0 errors and 2 skipped
    reimp = chem_c.post(
        '/api/inventory/import/?existing_mode=skip',
        {'file': io.BytesIO(exp_xlsx.content)},
        format='multipart',
    )
    assert reimp.status_code == 201
    assert reimp.data['skipped_count'] == 2
    assert reimp.data['error_count'] == 0

    # Full multi-sheet backup workbook
    backup = chem_c.get('/api/inventory/export/?mode=full_backup')
    assert backup.status_code == 200
    bwb = openpyxl.load_workbook(io.BytesIO(backup.content))
    for expected_sheet in [
        'Containers (Import Format)',
        'Chemical & Item Catalogue',
        'Labs & Storage Locations',
        'Off-Shelf Checkouts',
        'Usage Logs',
        'Stock Ledger',
    ]:
        assert expected_sheet in bwb.sheetnames
