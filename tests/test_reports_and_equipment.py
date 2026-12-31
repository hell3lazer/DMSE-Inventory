from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from equipment.models import EquipmentAsset
from inventory.models import Item
from inventory.services import receive_container
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def auth_client(user) -> APIClient:
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_oversight_dashboard_scoping_and_exports():
    lab_a = Lab.objects.create(code='LAB-A', name='Synthesis Lab')
    lab_b = Lab.objects.create(code='LAB-B', name='Testing Lab')
    cab = CabinetType.objects.create(code='GEN', name='General')
    loc_a = Location.objects.create(lab=lab_a, cabinet_type=cab, code='S1', name='Shelf 1')

    chemist = User.objects.create_user('chem', 'chem@uni.edu', 'StrongPass123!', is_chemist=True)
    academic = User.objects.create_user('acad', 'acad@uni.edu', 'StrongPass123!', is_academic_staff=True)
    student = User.objects.create_user('stud', 'stud@uni.edu', 'StrongPass123!', is_student=True)
    to_a = User.objects.create_user('to_a', 'toa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=to_a, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)

    item = Item.objects.create(name='Ethanol', item_type='chemical', default_unit='mL')
    receive_container(actor=chemist, item=item, lab=lab_a, location=loc_a, initial_quantity=Decimal('500'), unit='mL')

    # Student cannot access oversight dashboard
    assert auth_client(student).get('/api/reports/overview/').status_code == 403

    # Academic Staff sees all labs
    acad_dash = auth_client(academic).get('/api/reports/overview/')
    assert acad_dash.status_code == 200
    assert len(acad_dash.data['per_lab']) == 2
    assert acad_dash.data['kpis']['active_containers'] == 1

    # TO sees only their own lab (LAB-A)
    to_dash = auth_client(to_a).get('/api/reports/overview/')
    assert to_dash.status_code == 200
    assert len(to_dash.data['per_lab']) == 1
    assert to_dash.data['per_lab'][0]['lab_code'] == 'LAB-A'
    assert auth_client(to_a).get(f'/api/reports/overview/?lab={lab_b.id}').status_code == 403

    # Exports (CSV + PDF)
    inv_csv = auth_client(academic).get('/api/reports/inventory-export/?output=csv')
    assert inv_csv.status_code == 200
    assert b'Ethanol' in inv_csv.content

    inv_pdf = auth_client(academic).get('/api/reports/inventory-export/?output=pdf')
    assert inv_pdf.status_code == 200
    assert inv_pdf.content.startswith(b'%PDF')

    usage_csv = auth_client(academic).get('/api/reports/usage-export/')
    assert usage_csv.status_code == 200


@pytest.mark.django_db
def test_equipment_asset_and_checkout_workflow():
    lab_a = Lab.objects.create(code='LAB-A', name='Synthesis Lab')
    student = User.objects.create_user('stud', 'stud@uni.edu', 'StrongPass123!', is_student=True)
    la_a = User.objects.create_user('la_a', 'laa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=la_a, lab=lab_a, role=LabRole.ROLE_LAB_ATTENDANT)
    to_a = User.objects.create_user('to_a', 'toa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=to_a, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)

    spec = Item.objects.create(name='Analytical Balance 0.1mg', item_type='equipment', default_unit='units')
    # Only TO/Chemist/SysAdmin can register assets
    assert auth_client(la_a).post('/api/equipment-assets/', {
        'item': spec.id, 'asset_tag': 'EQ-001', 'lab': lab_a.id
    }, format='json').status_code == 403

    asset_resp = auth_client(to_a).post('/api/equipment-assets/', {
        'item': spec.id, 'serial_number': 'SN-998', 'lab': lab_a.id
    }, format='json')
    assert asset_resp.status_code == 201
    assert asset_resp.data['asset_tag'].startswith('DMSE-EQ-')
    asset_id = asset_resp.data['id']

    # Student requests checkout
    req = auth_client(student).post('/api/equipment-checkouts/', {
        'asset': asset_id, 'purpose': 'Weighing powder samples'
    }, format='json')
    assert req.status_code == 201
    chk_id = req.data['id']

    # LA approves checkout -> asset becomes checked_out
    app = auth_client(la_a).post(f'/api/equipment-checkouts/{chk_id}/approve-checkout/', {}, format='json')
    assert app.status_code == 200
    assert app.data['status'] == 'checked_out'
    assert EquipmentAsset.objects.get(pk=asset_id).status == EquipmentAsset.STATUS_CHECKED_OUT

    # LA marks returned -> asset becomes available
    ret = auth_client(la_a).post(f'/api/equipment-checkouts/{chk_id}/mark-returned/', {
        'condition_on_return': 'Clean and calibrated'
    }, format='json')
    assert ret.status_code == 200
    assert ret.data['status'] == 'returned'
    assert EquipmentAsset.objects.get(pk=asset_id).status == EquipmentAsset.STATUS_AVAILABLE
