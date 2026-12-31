import io

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from inventory.labels import compute_a4_grid_layout, render_container_labels_pdf
from inventory.models import ChemicalProfile, Container, Item, StorageGroup
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def roles_env(db):
    lab = Lab.objects.create(code='DMSE-POL', name='Polymer Lab')
    cab = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    loc = Location.objects.create(lab=lab, cabinet_type=cab, code='POL-01', name='Cabinet 1', cabinet='C1', row='2', column='3')
    sg = StorageGroup.objects.create(code='FLAM', name='Flammables')
    sa = User.objects.create_user('sa_v4', 'sav4@uom.lk', 'StrongPass123!', is_sys_admin=True)
    chem = User.objects.create_user('chem_v4', 'chemv4@uom.lk', 'StrongPass123!', is_chemist=True)
    to = User.objects.create_user('to_v4', 'tov4@uom.lk', 'StrongPass123!')
    LabRole.objects.create(user=to, lab=lab, role=LabRole.ROLE_TECHNICAL_OFFICER)
    return {'lab': lab, 'cab': cab, 'loc': loc, 'sg': sg, 'sa': sa, 'chem': chem, 'to': to}


@pytest.mark.django_db
def test_location_cabinet_row_column_and_legacy_import_alias(roles_env):
    sa_c = _client(roles_env['sa'])

    # Create location via API using cabinet/row/column and blank auto-generated code
    r = sa_c.post('/api/locations/', {
        'lab': roles_env['lab'].id,
        'cabinet_type': roles_env['cab'].id,
        'name': 'Cabinet 2 Row 1 Col 4',
        'cabinet': 'C2',
        'row': '1',
        'column': '4',
        'code': '',
    }, format='json')
    assert r.status_code == 201, r.data
    assert r.data['code']
    assert r.data['cabinet'] == 'C2'
    assert r.data['row'] == '1'
    assert r.data['column'] == '4'

    # Legacy room/shelf headers still import cleanly into row/column
    csv_legacy = (
        'lab_code,location_code,location_name,cabinet_type_code,cabinet_type_name,room,cabinet,shelf,is_active\n'
        'DMSE-POL,POL-LEG,Legacy Unit,FLAM,Flammables Cabinet,R3,C9,S5,true\n'
    )
    imp = sa_c.post(
        '/api/data-exchange/import/?entity=locations&existing_mode=merge',
        {'file': io.BytesIO(csv_legacy.encode('utf-8'))},
        format='multipart',
    )
    assert imp.status_code == 201, imp.data
    leg = Location.objects.get(code='POL-LEG')
    assert leg.cabinet == 'C9'
    assert leg.row == 'R3'
    assert leg.column == 'S5'


@pytest.mark.django_db
def test_role_based_manual_code_gates_and_auto_generation(roles_env):
    sa_c = _client(roles_env['sa'])
    chem_c = _client(roles_env['chem'])
    to_c = _client(roles_env['to'])

    item = Item.objects.create(name='Acetone AR', item_type='chemical', default_unit='mL')
    eq_item = Item.objects.create(name='Balance', item_type='equipment', default_unit='pcs')

    # Chemist CAN manually set container_code
    c_chem = chem_c.post('/api/containers/', {
        'item': item.id, 'lab': roles_env['lab'].id, 'location': roles_env['loc'].id,
        'initial_quantity': 500, 'unit': 'mL', 'container_code': 'DMSE-CH-900101',
    }, format='json')
    assert c_chem.status_code == 201, c_chem.data
    assert c_chem.data['container_code'] == 'DMSE-CH-900101'

    # TO CANNOT manually set container_code, but blank auto-generates
    c_to_block = to_c.post('/api/containers/', {
        'item': item.id, 'lab': roles_env['lab'].id, 'location': roles_env['loc'].id,
        'initial_quantity': 500, 'unit': 'mL', 'container_code': 'DMSE-CH-900102',
    }, format='json')
    assert c_to_block.status_code == 400
    c_to_auto = to_c.post('/api/containers/', {
        'item': item.id, 'lab': roles_env['lab'].id, 'location': roles_env['loc'].id,
        'initial_quantity': 500, 'unit': 'mL', 'container_code': '',
    }, format='json')
    assert c_to_auto.status_code == 201, c_to_auto.data
    assert c_to_auto.data['container_code']

    # Chemist CANNOT manually override SKU, cabinet_type.code, storage_group.code, location.code, supplier.code, asset_tag, custom_qr_url
    assert chem_c.post('/api/items/', {'name': 'ManualSKU', 'sku': 'CUSTOM-1', 'item_type': 'chemical', 'default_unit': 'mL'}, format='json').status_code == 400
    assert chem_c.post('/api/cabinet-types/', {'name': 'TempCab', 'code': 'TMPC'}, format='json').status_code == 400
    assert chem_c.post('/api/storage-groups/', {'name': 'TempSG', 'code': 'TSG'}, format='json').status_code == 400
    assert chem_c.post('/api/locations/', {'lab': roles_env['lab'].id, 'cabinet_type': roles_env['cab'].id, 'name': 'X', 'code': 'MAN-LOC'}, format='json').status_code == 400
    assert chem_c.post('/api/suppliers/', {'name': 'SupX', 'code': 'SUPX'}, format='json').status_code == 400
    assert chem_c.post('/api/equipment-assets/', {'item': eq_item.id, 'lab': roles_env['lab'].id, 'asset_tag': 'EQ-MAN-1'}, format='json').status_code == 400
    assert chem_c.patch(f"/api/containers/{c_chem.data['id']}/", {'custom_qr_url': 'https://example.com/q1'}, format='json').status_code == 400

    # Chemist auto-generation works when codes are omitted/blank
    assert chem_c.post('/api/items/', {'name': 'AutoSKU', 'item_type': 'chemical', 'default_unit': 'mL'}, format='json').status_code == 201
    assert chem_c.post('/api/cabinet-types/', {'name': 'AutoCab'}, format='json').status_code == 201
    assert chem_c.post('/api/storage-groups/', {'name': 'AutoSG'}, format='json').status_code == 201
    assert chem_c.post('/api/suppliers/', {'name': 'AutoSup'}, format='json').status_code == 201
    eq_auto = chem_c.post('/api/equipment-assets/', {'item': eq_item.id, 'lab': roles_env['lab'].id}, format='json')
    assert eq_auto.status_code == 201, eq_auto.data
    assert eq_auto.data['asset_tag'].startswith('DMSE-EQ-')

    # SysAdmin CAN manually set all codes
    assert sa_c.post('/api/items/', {'name': 'AdminSKU', 'sku': 'SA-SKU-1', 'item_type': 'chemical', 'default_unit': 'mL'}, format='json').status_code == 201
    assert sa_c.post('/api/cabinet-types/', {'name': 'AdminCab', 'code': 'ACAB'}, format='json').status_code == 201
    assert sa_c.post('/api/equipment-assets/', {'item': eq_item.id, 'lab': roles_env['lab'].id, 'asset_tag': 'SA-EQ-1'}, format='json').status_code == 201
    assert sa_c.patch(f"/api/containers/{c_chem.data['id']}/", {'custom_qr_url': 'https://example.com/sa-q1'}, format='json').status_code == 200


@pytest.mark.django_db
def test_fuzzy_and_synonym_chemical_duplicates_and_import_warning(roles_env):
    sa_c = _client(roles_env['sa'])

    i1 = Item.objects.create(name='Sulphuric Acid AR', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=i1)
    i2 = Item.objects.create(name='Sulfuric Acid', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=i2)
    i3 = Item.objects.create(name='Potasium Permanganate', item_type='chemical', default_unit='g')
    ChemicalProfile.objects.create(item=i3)
    i4 = Item.objects.create(name='Potassium Permanganate', item_type='chemical', default_unit='g')
    ChemicalProfile.objects.create(item=i4)

    dups = sa_c.get('/api/duplicates/')
    assert dups.status_code == 200
    assert len(dups.data['items']) >= 2
    match_types = {g.get('match_type') for g in dups.data['items']}
    assert match_types & {'variant', 'fuzzy', 'exact'}

    # Non-blocking fuzzy duplicate warning during Catalogue import
    csv_cat = (
        'sku,name,item_type,default_unit,cas_number\n'
        ',Sulfuric Acidd,chemical,mL,\n'
    )
    imp = sa_c.post(
        '/api/data-exchange/import/?entity=catalogue&existing_mode=merge',
        {'file': io.BytesIO(csv_cat.encode('utf-8'))},
        format='multipart',
    )
    assert imp.status_code == 201, imp.data
    assert imp.data['error_count'] == 0
    assert imp.data['warnings']


@pytest.mark.django_db
def test_matlab_dynamic_a4_qr_layout_and_pdf(roles_env):
    layout = compute_a4_grid_layout(rows=6, cols=5, margin_x_mm=12, margin_y_mm=12, gap_x_mm=4, gap_y_mm=4)
    assert layout['rows'] == 6
    assert layout['cols'] == 5
    assert layout['per_page'] == 30
    assert layout['cell_size_mm'] > 25
    assert layout['start_x_mm'] >= 12
    assert layout['start_y_mm'] >= 12

    item = Item.objects.create(name='Ethanol', item_type='chemical', default_unit='mL')
    containers = [
        Container.objects.create(item=item, lab=roles_env['lab'], location=roles_env['loc'], initial_quantity=500, current_quantity=500, unit='mL')
        for _ in range(4)
    ]
    pdf_bytes = render_container_labels_pdf(containers, rows=6, cols=5, margin_x_mm=12, margin_y_mm=12, gap_x_mm=4, gap_y_mm=4, show_grid=False)
    assert pdf_bytes.startswith(b'%PDF')
    assert len(pdf_bytes) > 1000
