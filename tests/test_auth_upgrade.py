from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import LabRole
from equipment.models import EquipmentAsset
from inventory.models import ChemicalProfile, Container, Item, StorageGroup
from labs.models import CabinetType, Lab, Location
from usage.models import ContainerCheckout

User = get_user_model()


@pytest.fixture
def auth_env(db):
    lab = Lab.objects.create(code='DMSE-TST', name='Test Materials Lab')
    cab = CabinetType.objects.create(code='GEN', name='General Shelf')
    loc = Location.objects.create(lab=lab, cabinet_type=cab, code='SHELF-1', name='Shelf 1')
    sg = StorageGroup.objects.create(code='SOLV', name='Solvents')

    sysadmin = User.objects.create_user('sa_u', 'sa@uom.lk', 'StrongPass123!', is_sys_admin=True)
    chemist = User.objects.create_user('ch_u', 'ch@uom.lk', 'StrongPass123!', is_chemist=True)
    student = User.objects.create_user('st_u', 'st@uom.lk', 'StrongPass123!', is_student=True)
    to_user = User.objects.create_user('to_u', 'to@uom.lk', 'StrongPass123!')
    LabRole.objects.create(user=to_user, lab=lab, role=LabRole.ROLE_TECHNICAL_OFFICER)
    la_user = User.objects.create_user('la_u', 'la@uom.lk', 'StrongPass123!')
    LabRole.objects.create(user=la_user, lab=lab, role=LabRole.ROLE_LAB_ATTENDANT)

    chem_item = Item.objects.create(name='Ethanol AR', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=chem_item, cas_number='64-17-5', storage_group=sg, is_controlled=False)
    ctrl_item = Item.objects.create(name='Sulfuric Acid Conc', item_type='chemical', default_unit='mL')
    ChemicalProfile.objects.create(item=ctrl_item, cas_number='7664-93-9', storage_group=sg, is_controlled=True)
    eq_item = Item.objects.create(name='Muffle Furnace', item_type='equipment', default_unit='pcs')

    container = Container.objects.create(
        item=chem_item, lab=lab, location=loc,
        initial_quantity=1000, current_quantity=900, unit='mL',
    )
    ctrl_container = Container.objects.create(
        item=ctrl_item, lab=lab, location=loc,
        initial_quantity=500, current_quantity=500, unit='mL',
    )
    asset = EquipmentAsset.objects.create(item=eq_item, lab=lab, asset_tag='EQ-TEST-1')
    ContainerCheckout.objects.create(
        container=container,
        user=student,
        removal_scope=ContainerCheckout.SCOPE_OUT_OF_LAB,
        destination_room='B204',
        keeping_spot='Fume Hood 1',
        supervisor_name='Dr. Silva',
        purpose='Synthesis exp',
        expected_return_at=timezone.now() + timedelta(hours=3),
        status=ContainerCheckout.STATUS_CHECKED_OUT,
    )
    return {
        'lab': lab, 'loc': loc, 'sg': sg, 'cab': cab,
        'sysadmin': sysadmin, 'chemist': chemist, 'student': student,
        'to': to_user, 'la': la_user,
        'chem_item': chem_item, 'ctrl_item': ctrl_item,
        'container': container, 'ctrl_container': ctrl_container,
        'asset': asset,
    }


@pytest.mark.django_db
def test_non_leaking_login_errors_lockout_and_unlock(auth_env):
    client = APIClient()

    # Unknown user and wrong password return identical 401 invalid_credentials
    r_unknown = client.post('/api/auth/login/', {'username': 'does_not_exist', 'password': 'WrongPassword1!'})
    r_wrong = client.post('/api/auth/login/', {'username': 'st_u', 'password': 'WrongPassword1!'})
    assert r_unknown.status_code == 401
    assert r_wrong.status_code == 401
    assert r_unknown.data['code'] == 'invalid_credentials'
    assert r_wrong.data['code'] == 'invalid_credentials'
    assert r_unknown.data['detail'] == r_wrong.data['detail']

    # Disabled account checked ONLY after password matches
    disabled_user = User.objects.create_user('dis_u', 'dis@uom.lk', 'ValidPass123!', is_active=False)
    r_dis_wrong = client.post('/api/auth/login/', {'username': 'dis_u', 'password': 'WrongPassword!'})
    assert r_dis_wrong.status_code == 401
    assert r_dis_wrong.data['code'] == 'invalid_credentials'
    r_dis_right = client.post('/api/auth/login/', {'username': 'dis_u', 'password': 'ValidPass123!'})
    assert r_dis_right.status_code == 403
    assert r_dis_right.data['code'] == 'account_disabled'

    # 5 failed attempts lock st_u -> HTTP 423
    for _ in range(4):  # already had 1 failure above
        r = client.post('/api/auth/login/', {'username': 'st_u', 'password': 'BadPassword!'})
    assert r.status_code == 423
    assert r.data['code'] == 'account_locked'

    # Even right password is blocked while locked
    r_locked_ok_pw = client.post('/api/auth/login/', {'username': 'st_u', 'password': 'StrongPass123!'})
    assert r_locked_ok_pw.status_code == 423

    # Technical Officer can unlock student account
    to_client = APIClient()
    to_client.force_authenticate(user=auth_env['to'])
    u_resp = to_client.post(f"/api/users/{auth_env['student'].id}/unlock/")
    assert u_resp.status_code == 200

    # Student can now sign in normally and counters reset
    r_ok = client.post('/api/auth/login/', {'username': 'st_u', 'password': 'StrongPass123!'})
    assert r_ok.status_code == 200
    auth_env['student'].refresh_from_db()
    assert auth_env['student'].failed_login_attempts == 0
    assert auth_env['student'].locked_until is None


@pytest.mark.django_db
def test_guest_mode_read_only_and_redaction(auth_env):
    client = APIClient()
    g_resp = client.post('/api/auth/guest/')
    assert g_resp.status_code == 200
    assert g_resp.data['user']['is_guest'] is True
    token = g_resp.data['access']

    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    # Allowed read-only endpoints
    assert client.get('/api/auth/me/').status_code == 200
    assert client.get('/api/labs/').status_code == 200
    assert client.get('/api/items/').status_code == 200
    assert client.get('/api/equipment-assets/').status_code == 200

    c_resp = client.get('/api/containers/')
    assert c_resp.status_code == 200
    rows = c_resp.data['results']
    ethanol_row = next(r for r in rows if r['id'] == auth_env['container'].id)
    assert ethanol_row['active_checkout'] is not None
    assert ethanol_row['active_checkout']['username'] == 'redacted'
    assert ethanol_row['active_checkout']['user_full_name'] == 'Lab User'
    assert ethanol_row['active_checkout']['supervisor_name'] == ''
    assert ethanol_row['active_checkout']['destination_room'] == 'B204'

    # QR resolve works read-only for guest
    res_qr = client.get(f"/api/containers/resolve/{auth_env['container'].qr_token}/")
    assert res_qr.status_code == 200
    assert res_qr.data['active_checkout']['username'] == 'redacted'

    # Restricted reads & all writes are 403
    assert client.get('/api/users/').status_code == 403
    assert client.get('/api/ledger/').status_code == 403
    assert client.get('/api/usage-logs/').status_code == 403
    assert client.get('/api/equipment-checkouts/').status_code == 403
    assert client.get('/api/reports/overview/').status_code == 403
    assert client.get('/api/data-exchange/entities/').status_code == 403
    assert client.post('/api/labs/', {'code': 'X', 'name': 'Hack'}).status_code == 403
    assert client.post('/api/usage-logs/', {'container': auth_env['container'].id, 'amount': 5, 'unit': 'mL', 'purpose': 'x'}).status_code == 403


@pytest.mark.django_db
def test_sysadmin_super_role_and_lab_attendant_dashboard(auth_env):
    sa_client = APIClient()
    sa_client.force_authenticate(user=auth_env['sysadmin'])

    # SysAdmin can create catalogue item (previously Chemist-only)
    item_resp = sa_client.post('/api/items/', {
        'name': 'Admin Added Reagent',
        'item_type': 'chemical',
        'default_unit': 'g',
        'chemical_profile': {'cas_number': '123-45-6', 'is_controlled': False},
    }, format='json')
    assert item_resp.status_code == 201

    # SysAdmin can edit container metadata while preserving container_code & QR
    orig_code = auth_env['container'].container_code
    orig_qr = auth_env['container'].qr_token
    upd_resp = sa_client.patch(f"/api/containers/{auth_env['container'].id}/", {'notes': 'SysAdmin edited note'})
    assert upd_resp.status_code == 200
    assert upd_resp.data['container_code'] == orig_code
    assert upd_resp.data['qr_token'] == orig_qr

    # Student submits controlled usage log; SysAdmin can confirm it
    st_client = APIClient()
    st_client.force_authenticate(user=auth_env['student'])
    log_resp = st_client.post('/api/usage-logs/', {
        'container': auth_env['ctrl_container'].id,
        'amount': '10',
        'unit': 'mL',
        'purpose': 'Controlled test',
    })
    assert log_resp.status_code == 201
    assert log_resp.data['status'] == 'pending_chemist'

    dec_resp = sa_client.post(f"/api/usage-logs/{log_resp.data['id']}/chemist-confirm/", {'note': 'OK'})
    assert dec_resp.status_code == 200
    assert dec_resp.data['status'] in ('approved', 'confirmed', 'submitted')

    # Lab Attendant can access scoped /api/reports/overview/
    la_client = APIClient()
    la_client.force_authenticate(user=auth_env['la'])
    dash_resp = la_client.get('/api/reports/overview/')
    assert dash_resp.status_code == 200
