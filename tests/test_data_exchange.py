import io
import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from inventory.models import ChemicalProfile, Container, Item, StorageGroup
from labs.models import CabinetType, Lab, Location

User = get_user_model()


@pytest.fixture
def sa_client(db):
    user = User.objects.create_user('sa_dx', 'sadx@uom.lk', 'StrongPass123!', is_sys_admin=True)
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_data_exchange_entities_template_and_combined_roundtrip(sa_client):
    # Entities list includes all 7 importable + 5 audit-only entities (incl. account_audits for SysAdmin)
    e_resp = sa_client.get('/api/data-exchange/entities/')
    assert e_resp.status_code == 200
    entities = e_resp.data['entities']
    keys = {e['key'] for e in entities}
    assert {'labs', 'locations', 'storage_rules', 'catalogue', 'containers', 'equipment', 'users'}.issubset(keys)
    assert {'off_shelf', 'usage_logs', 'equipment_checkouts', 'ledger', 'account_audits'}.issubset(keys)
    assert len(entities) == 12

    # Download combined blank template
    t_resp = sa_client.get('/api/data-exchange/template/?entity=all&output=xlsx')
    assert t_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(t_resp.content))
    assert 'Labs' in wb.sheetnames
    assert 'Locations' in wb.sheetnames
    assert 'Users & Roles' in wb.sheetnames

    # Build a fresh combined workbook in dependency order
    imp_wb = openpyxl.Workbook()
    ws_labs = imp_wb.active
    ws_labs.title = 'Labs'
    ws_labs.append(['code', 'name', 'building', 'floor', 'room', 'description', 'incharge_name', 'incharge_email', 'incharge_phone', 'is_active'])
    ws_labs.append(['DX-LAB', 'Data Exchange Lab', 'Block C', '1', 'C101', 'Test lab', 'Dr. A', 'a@uom.lk', '011', 'true'])

    ws_loc = imp_wb.create_sheet('Locations')
    ws_loc.append(['lab_code', 'location_code', 'location_name', 'cabinet_type_code', 'cabinet_type_name', 'room', 'cabinet', 'shelf', 'notes', 'is_active'])
    ws_loc.append(['DX-LAB', 'DX-F1', 'Flam Cab', 'FLAM', 'Flammables', 'C101', 'F1', 'S1', '', 'true'])

    ws_sr = imp_wb.create_sheet('Storage Rules')
    ws_sr.append(['storage_group_code', 'storage_group_name', 'cabinet_type_code', 'cabinet_type_name', 'rule_mode', 'note'])
    ws_sr.append(['FLAM', 'Flammables', 'ACID', 'Corrosives Cabinet', 'block', 'Keep flammables away from acids'])

    ws_cat = imp_wb.create_sheet('Catalogue')
    ws_cat.append(['sku', 'name', 'item_type', 'category', 'default_unit', 'reorder_level', 'cas_number', 'is_controlled'])
    ws_cat.append(['DX-CHEM-1', 'Methanol AR', 'chemical', 'Solvent', 'mL', '100', '67-56-1', 'false'])

    ws_cnt = imp_wb.create_sheet('Containers')
    ws_cnt.append([
        'lab_code', 'location_code', 'item_name', 'sku', 'cas_number', 'formula', 'category',
        'hazard_level', 'ghs_pictograms', 'is_controlled', 'storage_group_code', 'density_g_per_ml',
        'reorder_level', 'container_code', 'lot_number', 'supplier_name', 'initial_quantity', 'unit',
        'received_date', 'expiry_date', 'notes',
    ])
    ws_cnt.append([
        'DX-LAB', 'DX-F1', 'Methanol AR', 'DX-CHEM-1', '67-56-1', 'CH4O', 'Solvent',
        'medium', 'flammable', 'false', 'FLAM', '0.79', '100', 'DX-BTL-001', 'LOT-X', 'Merck',
        '1000', 'mL', '2026-01-10', '2028-01-10', 'Imported via combined workbook',
    ])

    ws_eq = imp_wb.create_sheet('Equipment')
    ws_eq.append(['asset_tag', 'item_sku', 'item_name', 'item_type', 'serial_number', 'lab_code', 'location_code', 'status'])
    ws_eq.append(['DX-EQ-001', '', 'Hotplate Stirrer', 'equipment', 'SN-HP-1', 'DX-LAB', 'DX-F1', 'available'])

    ws_u = imp_wb.create_sheet('Users & Roles')
    ws_u.append(['username', 'email', 'first_name', 'last_name', 'student_or_staff_id', 'department', 'is_active', 'is_student', 'lab_roles'])
    ws_u.append(['dx_stud_1', 'dxstud1@uom.lk', 'Nimal', 'Silva', '269999X', 'DMSE', 'true', 'true', 'DX-LAB:lab_attendant'])

    buf = io.BytesIO()
    imp_wb.save(buf)
    buf.seek(0)

    # Dry run first -> nothing committed
    dry = sa_client.post('/api/data-exchange/import/?entity=all&dry_run=true', {'file': buf}, format='multipart')
    assert dry.status_code == 200
    assert dry.data['error_count'] == 0, dry.data
    assert not Lab.objects.filter(code='DX-LAB').exists()

    # Actual import -> all entities created + temporary credential returned
    buf.seek(0)
    imp = sa_client.post('/api/data-exchange/import/?entity=all&dry_run=false', {'file': buf}, format='multipart')
    assert imp.status_code == 201, imp.data
    assert imp.data['error_count'] == 0
    assert Lab.objects.filter(code='DX-LAB').exists()
    assert Location.objects.filter(code='DX-F1').exists()
    assert Container.objects.filter(container_code='DX-BTL-001').exists()
    assert User.objects.filter(username='dx_stud_1').exists()
    assert len(imp.data['created_credentials']) == 1
    assert imp.data['created_credentials'][0]['username'] == 'dx_stud_1'

    # Full combined export includes all 11 entity sheets (+ optional Backup Summary/Info sheet)
    exp = sa_client.get('/api/data-exchange/export/?entities=all&output=xlsx')
    assert exp.status_code == 200
    exp_wb = openpyxl.load_workbook(io.BytesIO(exp.content))
    for required_sheet in (
        'Labs', 'Locations', 'Storage Rules', 'Catalogue', 'Containers', 'Equipment',
        'Users & Roles', 'Off-Shelf Checkouts', 'Usage Logs', 'Equipment Checkouts', 'Stock Ledger',
    ):
        assert required_sheet in exp_wb.sheetnames, f'Missing {required_sheet} in {exp_wb.sheetnames}'
