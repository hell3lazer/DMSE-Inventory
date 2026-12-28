import io
from decimal import Decimal

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from inventory.models import ChemicalProfile, Container, Item, LedgerEntry, StorageGroup, Supplier
from labs.models import CabinetType, Lab, Location
from usage.models import UsageLog

User = get_user_model()


def _c(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def full_env(db):
    lab = Lab.objects.create(code='LAB-1', name='Main Materials Lab')
    cab = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    loc = Location.objects.create(lab=lab, cabinet_type=cab, code='F-01', name='Flam Unit 1', room='B201', cabinet='C1', shelf='S1')
    sg = StorageGroup.objects.create(code='FLAM', name='Flammables')
    sa = User.objects.create_user('sa_h', 'sah@uom.lk', 'StrongPass123!', is_sys_admin=True)
    chem = User.objects.create_user('chem_h', 'chemh@uom.lk', 'StrongPass123!', is_chemist=True)
    to = User.objects.create_user('to_h', 'toh@uom.lk', 'StrongPass123!')
    LabRole.objects.create(user=to, lab=lab, role=LabRole.ROLE_TECHNICAL_OFFICER)
    stud = User.objects.create_user('stud_h', 'studh@uom.lk', 'StrongPass123!', is_student=True)
    return {'lab': lab, 'cab': cab, 'loc': loc, 'sg': sg, 'sa': sa, 'chem': chem, 'to': to, 'stud': stud}


@pytest.mark.django_db
def test_hierarchy_crud_and_protected_delete(full_env):
    sa_c = _c(full_env['sa'])

    # CabinetType create, edit, and delete
    cab2 = sa_c.post('/api/cabinet-types/', {'code': 'COLD', 'name': 'Cold Storage'}, format='json')
    assert cab2.status_code == 201
    cab2_id = cab2.data['id']
    assert sa_c.patch(f'/api/cabinet-types/{cab2_id}/', {'name': '4C Fridge'}, format='json').status_code == 200
    assert sa_c.delete(f'/api/cabinet-types/{cab2_id}/').status_code in (200, 204)

    # Protected CabinetType returns clean 400 (not 500)
    assert sa_c.delete(f"/api/cabinet-types/{full_env['cab'].id}/").status_code == 400

    # Lab edit + protected delete
    assert sa_c.patch(f"/api/labs/{full_env['lab'].id}/", {'building': 'Block A'}, format='json').status_code == 200
    assert sa_c.delete(f"/api/labs/{full_env['lab'].id}/").status_code in (200, 204)

    # Blank SKU auto-generates and is preserved across edit
    item_r = sa_c.post('/api/items/', {'name': 'Hexane AR', 'sku': '', 'item_type': 'chemical', 'default_unit': 'mL'}, format='json')
    assert item_r.status_code == 201
    sku = item_r.data['sku']
    assert sku.startswith('CHEM-')
    edit_item = sa_c.patch(f"/api/items/{item_r.data['id']}/", {'name': 'Hexane HPLC', 'sku': ''}, format='json')
    assert edit_item.status_code == 200
    assert edit_item.data['sku'] == sku


@pytest.mark.django_db
def test_qr_binding_import_export_and_merge_overwrite(full_env):
    sa_c = _c(full_env['sa'])
    item = Item.objects.create(name='Toluene', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=item, cas_number='108-88-3', storage_group=full_env['sg'])

    # Import CSV with blank SKU and blank container_code -> auto-generates without errors
    csv_new = (
        'id,lab_code,location_code,item_name,sku,container_code,initial_quantity,unit,lot_number,notes,qr_url\n'
        ',LAB-1,F-01,Toluene,,,500,mL,LOT-A,First note,\n'
        ',LAB-1,F-01,Xylene,,,250,mL,LOT-B,Custom QR bottle,https://legacy.uom.lk/bottle/XYL-99\n'
    )
    r_imp = sa_c.post('/api/data-exchange/import/?entity=containers&existing_mode=merge', {'file': io.BytesIO(csv_new.encode('utf-8'))}, format='multipart')
    assert r_imp.status_code == 201, r_imp.data
    assert r_imp.data['imported_count'] == 2
    assert r_imp.data['error_count'] == 0

    c_tol = Container.objects.get(item__name='Toluene')
    assert c_tol.qr_token == c_tol.container_code
    c_xyl = Container.objects.get(item__name='Xylene')
    assert c_xyl.custom_qr_url == 'https://legacy.uom.lk/bottle/XYL-99'
    assert sa_c.get(f'/api/containers/resolve-code/?code={c_xyl.custom_qr_url}').status_code == 200

    # Template-format export includes id & qr_url and omits Backup Info sheet
    exp = sa_c.get('/api/data-exchange/export/?entities=all&template_format=true&output=xlsx')
    assert exp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(exp.content))
    assert 'Backup Info' not in wb.sheetnames
    ws_cnt = wb['Containers']
    headers = [cell.value for cell in ws_cnt[1]]
    assert 'id' in headers and 'qr_url' in headers

    # Merge by ID preserves existing notes when blank cell supplied, updates lot_number, keeps QR
    csv_merge = (
        'id,lab_code,location_code,item_name,sku,container_code,initial_quantity,unit,lot_number,notes,qr_url\n'
        f'{c_tol.id},LAB-1,F-01,Toluene,,,450,mL,LOT-A-REV,,\n'
    )
    r_merge = sa_c.post('/api/data-exchange/import/?entity=containers&existing_mode=merge', {'file': io.BytesIO(csv_merge.encode('utf-8'))}, format='multipart')
    assert r_merge.status_code == 201, r_merge.data
    c_tol.refresh_from_db()
    assert c_tol.lot_number == 'LOT-A-REV'
    assert c_tol.notes == 'First note'
    assert c_tol.current_quantity == Decimal('450.0000')
    assert c_tol.qr_token == c_tol.container_code

    # Overwrite clears optional blank notes while preserving container_code & QR
    r_ov = sa_c.post('/api/data-exchange/import/?entity=containers&existing_mode=overwrite', {'file': io.BytesIO(csv_merge.encode('utf-8'))}, format='multipart')
    assert r_ov.status_code == 201, r_ov.data
    c_tol.refresh_from_db()
    assert c_tol.notes == ''
    assert c_tol.qr_token == c_tol.container_code

    # Non-admin blocked from replace_missing=true
    to_c = _c(full_env['to'])
    assert to_c.post('/api/data-exchange/import/?entity=containers&existing_mode=overwrite&replace_missing=true', {'file': io.BytesIO(csv_merge.encode('utf-8'))}, format='multipart').status_code == 403

    # SysAdmin replace_missing retires absent containers cleanly
    r_rep = sa_c.post('/api/data-exchange/import/?entity=containers&existing_mode=overwrite&replace_missing=true', {'file': io.BytesIO(csv_merge.encode('utf-8'))}, format='multipart')
    assert r_rep.status_code == 201, r_rep.data
    assert r_rep.data['removed_count'] == 1
    c_xyl.refresh_from_db()
    assert c_xyl.status == Container.STATUS_DISPOSED


@pytest.mark.django_db
def test_sysadmin_only_duplicate_detection_and_merge(full_env):
    sa_c = _c(full_env['sa'])

    # Non-admins blocked from duplicate detection & merging
    for key in ('chem', 'to', 'stud'):
        assert _c(full_env[key]).get('/api/duplicates/').status_code == 403
        assert _c(full_env[key]).post('/api/duplicates/merge/', {'entity_type': 'items', 'primary_id': 1, 'duplicate_ids': [2]}, format='json').status_code == 403

    # Duplicate catalogue items (same CAS)
    i1 = Item.objects.create(name='Ethanol', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=i1, cas_number='64-17-5')
    i2 = Item.objects.create(name='Ethyl Alcohol', item_type='chemical', default_unit='mL', description='Backfilled desc')
    ChemicalProfile.objects.create(item=i2, cas_number='64-17-5')

    # Duplicate containers (same item, lab, lot, location)
    c1 = Container.objects.create(item=i1, lab=full_env['lab'], location=full_env['loc'], lot_number='LOT-1', initial_quantity=500, current_quantity=400, unit='mL')
    c2 = Container.objects.create(item=i1, lab=full_env['lab'], location=full_env['loc'], lot_number='LOT-1', initial_quantity=300, current_quantity=300, unit='mL')
    LedgerEntry.objects.create(container=c2, entry_type='receive', delta_quantity=300, before_quantity=0, after_quantity=300, unit='mL', actor=full_env['sa'])
    UsageLog.objects.create(
        container=c2, user=full_env['stud'], amount_entered=10, unit_entered='mL',
        amount_container_unit=10, purpose='Dup log', status='submitted',
    )

    dups = sa_c.get('/api/duplicates/')
    assert dups.status_code == 200
    assert len(dups.data['items']) == 1
    assert len(dups.data['containers']) == 1

    # Merge items preserves primary SKU and re-points containers without changing container QR
    orig_c1_code, orig_c1_qr = c1.container_code, c1.qr_token
    m_item = sa_c.post('/api/duplicates/merge/', {'entity_type': 'items', 'primary_id': i1.id, 'duplicate_ids': [i2.id]}, format='json')
    assert m_item.status_code == 200
    assert m_item.data['preserved_sku'] == i1.sku
    assert not Item.objects.filter(pk=i2.id).exists()
    i1.refresh_from_db()
    assert i1.description == 'Backfilled desc'

    # Merge containers preserves primary code/QR, sums stock via ledger, re-points usage log
    m_cnt = sa_c.post('/api/duplicates/merge/', {'entity_type': 'containers', 'primary_id': c1.id, 'duplicate_ids': [c2.id], 'sum_quantities': True}, format='json')
    assert m_cnt.status_code == 200
    c1.refresh_from_db()
    assert c1.container_code == orig_c1_code
    assert c1.qr_token == orig_c1_qr
    assert c1.current_quantity == Decimal('700.0000')
    assert UsageLog.objects.filter(container=c1, purpose='Dup log').exists()
    c2.refresh_from_db()
    assert c2.status == Container.STATUS_DISPOSED
