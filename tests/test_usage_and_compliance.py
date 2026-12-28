import datetime
import uuid
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models import Sum
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import LabRole
from compliance.models import Notification
from inventory.models import ChemicalProfile, Container, Item, LedgerEntry
from inventory.services import receive_container
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def auth_client(user) -> APIClient:
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def usage_env(db):
    lab_a = Lab.objects.create(code='LAB-A', name='Synthesis Lab')
    lab_b = Lab.objects.create(code='LAB-B', name='Polymer Lab')
    cab = CabinetType.objects.create(code='GEN', name='General Shelf')
    loc_a = Location.objects.create(lab=lab_a, cabinet_type=cab, code='S-1', name='Shelf 1')
    loc_b = Location.objects.create(lab=lab_b, cabinet_type=cab, code='S-2', name='Shelf 2')

    chemist = User.objects.create_user('chem', 'chem@uni.edu', 'StrongPass123!', is_chemist=True)
    academic = User.objects.create_user('acad', 'acad@uni.edu', 'StrongPass123!', is_academic_staff=True)
    student = User.objects.create_user('stud', 'stud@uni.edu', 'StrongPass123!', is_student=True)
    to_a = User.objects.create_user('to_a', 'toa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=to_a, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)
    la_a = User.objects.create_user('la_a', 'laa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=la_a, lab=lab_a, role=LabRole.ROLE_LAB_ATTENDANT)
    la_b = User.objects.create_user('la_b', 'lab@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=la_b, lab=lab_b, role=LabRole.ROLE_LAB_ATTENDANT)

    acetone = Item.objects.create(
        name='Acetone',
        item_type='chemical',
        default_unit='mL',
        reorder_level=Decimal('1200'),
    )
    ChemicalProfile.objects.create(
        item=acetone,
        cas_number='67-64-1',
        density_g_per_ml=Decimal('0.7845'),
        is_controlled=False,
    )
    bottle_a, _ = receive_container(
        actor=chemist,
        item=acetone,
        lab=lab_a,
        location=loc_a,
        initial_quantity=Decimal('1000'),
        unit='mL',
        expiry_date=timezone.localdate() + datetime.timedelta(days=15),
    )

    kcn = Item.objects.create(name='Potassium Cyanide', item_type='chemical', default_unit='g')
    ChemicalProfile.objects.create(
        item=kcn,
        cas_number='151-50-8',
        is_controlled=True,
        regulation_category='Schedule 1 Poison',
    )
    bottle_b, _ = receive_container(
        actor=chemist,
        item=kcn,
        lab=lab_b,
        location=loc_b,
        initial_quantity=Decimal('100'),
        unit='g',
    )

    return {
        'lab_a': lab_a,
        'lab_b': lab_b,
        'chemist': chemist,
        'academic': academic,
        'student': student,
        'to_a': to_a,
        'la_a': la_a,
        'la_b': la_b,
        'bottle_a': bottle_a,
        'bottle_b': bottle_b,
    }


@pytest.mark.django_db
def test_non_controlled_student_log_idempotency_and_review_flows(usage_env):
    stud_c = auth_client(usage_env['student'])
    acad_c = auth_client(usage_env['academic'])
    la_a_c = auth_client(usage_env['la_a'])
    la_b_c = auth_client(usage_env['la_b'])
    bottle = usage_env['bottle_a']

    # Academic staff cannot submit usage logs
    assert acad_c.post('/api/usage-logs/', {
        'container': bottle.id, 'amount': '10', 'unit': 'mL', 'purpose': 'Test'
    }, format='json').status_code == 403

    # Student submits non-controlled log -> immediate deduction
    uid = str(uuid.uuid4())
    resp1 = stud_c.post('/api/usage-logs/', {
        'container': bottle.id,
        'amount': '100',
        'unit': 'mL',
        'purpose': 'Washing glassware',
        'client_uuid': uid,
    }, format='json')
    assert resp1.status_code == 201
    assert resp1.data['status'] == 'submitted'
    log_id = resp1.data['id']

    bottle.refresh_from_db()
    assert bottle.current_quantity == Decimal('900.0000')

    # Idempotent replay with same client_uuid does NOT deduct again
    resp2 = stud_c.post('/api/usage-logs/', {
        'container': bottle.id,
        'amount': '100',
        'unit': 'mL',
        'purpose': 'Washing glassware',
        'client_uuid': uid,
    }, format='json')
    assert resp2.status_code == 200
    assert resp2.data['idempotent_replay'] is True
    bottle.refresh_from_db()
    assert bottle.current_quantity == Decimal('900.0000')

    # Cannot exceed available stock
    over = stud_c.post('/api/usage-logs/', {
        'container': bottle.id,
        'amount': '950',
        'unit': 'mL',
        'purpose': 'Too much',
    }, format='json')
    assert over.status_code == 400

    # LA from Lab B cannot review Lab A log (not even visible in Lab B queryset)
    assert la_b_c.post(f'/api/usage-logs/{log_id}/review/', {'decision': 'verify'}, format='json').status_code in (403, 404)

    # LA from Lab A corrects amount from 100 mL to 150 mL
    corr = la_a_c.post(f'/api/usage-logs/{log_id}/review/', {
        'decision': 'correct',
        'corrected_amount': '150',
        'corrected_unit': 'mL',
        'note': 'Measured 150 mL on bench log',
    }, format='json')
    assert corr.status_code == 200
    assert corr.data['status'] == 'corrected'
    bottle.refresh_from_db()
    assert bottle.current_quantity == Decimal('850.0000')
    assert bottle.ledger_entries.aggregate(s=Sum('delta_quantity'))['s'] == bottle.current_quantity

    # Second log rejected -> stock fully restored
    log2 = stud_c.post('/api/usage-logs/', {
        'container': bottle.id,
        'amount': '50',
        'unit': 'mL',
        'purpose': 'Mistaken entry',
    }, format='json')
    assert log2.status_code == 201
    bottle.refresh_from_db()
    assert bottle.current_quantity == Decimal('800.0000')

    rej = la_a_c.post(f'/api/usage-logs/{log2.data["id"]}/review/', {
        'decision': 'reject',
        'note': 'Bottle was not used',
    }, format='json')
    assert rej.status_code == 200
    assert rej.data['status'] == 'rejected'
    bottle.refresh_from_db()
    assert bottle.current_quantity == Decimal('850.0000')


@pytest.mark.django_db
def test_controlled_chemical_requires_chemist_confirmation(usage_env):
    stud_c = auth_client(usage_env['student'])
    to_c = auth_client(usage_env['to_a'])
    chem_c = auth_client(usage_env['chemist'])
    bottle_b = usage_env['bottle_b']

    # Student logs controlled substance in Lab B -> pending_chemist, NO stock deduction
    resp = stud_c.post('/api/usage-logs/', {
        'container': bottle_b.id,
        'amount': '5',
        'unit': 'g',
        'purpose': 'Electroplating bath',
    }, format='json')
    assert resp.status_code == 201
    assert resp.data['status'] == 'pending_chemist'
    log_id = resp.data['id']

    bottle_b.refresh_from_db()
    assert bottle_b.current_quantity == Decimal('100.0000')
    assert Notification.objects.filter(recipient=usage_env['chemist'], category=Notification.CAT_CONTROLLED).count() == 1

    # TO cannot confirm or review pending_chemist log
    assert to_c.post(f'/api/usage-logs/{log_id}/chemist-confirm/', {}, format='json').status_code == 403
    assert to_c.post(f'/api/usage-logs/{log_id}/review/', {'decision': 'verify'}, format='json').status_code in (400, 403, 404)

    # Chemist confirms -> stock deducted, status becomes submitted
    conf = chem_c.post(f'/api/usage-logs/{log_id}/chemist-confirm/', {'note': 'Approved'}, format='json')
    assert conf.status_code == 200
    assert conf.data['status'] == 'submitted'
    bottle_b.refresh_from_db()
    assert bottle_b.current_quantity == Decimal('95.0000')

    # Another controlled request rejected by Chemist -> stock unchanged
    resp2 = stud_c.post('/api/usage-logs/', {
        'container': bottle_b.id,
        'amount': '10',
        'unit': 'g',
        'purpose': 'Unapproved test',
    }, format='json')
    rej = chem_c.post(f'/api/usage-logs/{resp2.data["id"]}/chemist-reject/', {'note': 'No permit'}, format='json')
    assert rej.status_code == 200
    assert rej.data['status'] == 'rejected'
    bottle_b.refresh_from_db()
    assert bottle_b.current_quantity == Decimal('95.0000')


@pytest.mark.django_db
def test_compliance_alerts_controlled_register_and_stock_take(usage_env):
    chem_c = auth_client(usage_env['chemist'])
    acad_c = auth_client(usage_env['academic'])
    to_c = auth_client(usage_env['to_a'])

    # Alerts summary flags low stock (1000 <= 1200), expiring within 15d, and missing SDS
    alerts = chem_c.get('/api/compliance/alerts/?days=30')
    assert alerts.status_code == 200
    assert len(alerts.data['low_stock_items']) >= 1
    assert len(alerts.data['expiring_containers']) >= 1
    assert len(alerts.data['outdated_sds']) >= 2

    # Daily management command creates deduped notifications
    call_command('run_compliance_alerts')
    count_first = Notification.objects.count()
    assert count_first > 0
    call_command('run_compliance_alerts')
    assert Notification.objects.count() == count_first

    # Controlled register exports (JSON, CSV, PDF) for Chemist & Academic Staff
    assert acad_c.get('/api/compliance/controlled-register/').data['count'] >= 1
    csv_resp = acad_c.get('/api/compliance/controlled-register/?output=csv')
    assert csv_resp.status_code == 200
    assert b'Potassium Cyanide' in csv_resp.content
    pdf_resp = acad_c.get('/api/compliance/controlled-register/?output=pdf')
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b'%PDF')

    # Stock-take in Lab A signed off by TO adjusts bottle_a
    st_resp = to_c.post('/api/stock-takes/', {'lab': usage_env['lab_a'].id, 'notes': 'Monthly count'}, format='json')
    assert st_resp.status_code == 201
    st_id = st_resp.data['id']
    bottle_a = usage_env['bottle_a']

    upd = to_c.post(f'/api/stock-takes/{st_id}/update-counts/', {
        'lines': [{'container': bottle_a.id, 'counted_quantity': '925', 'note': 'Evaporation'}]
    }, format='json')
    assert upd.status_code == 200

    sign = to_c.post(f'/api/stock-takes/{st_id}/sign-off/', {}, format='json')
    assert sign.status_code == 200
    assert sign.data['status'] == 'signed_off'
    bottle_a.refresh_from_db()
    assert bottle_a.current_quantity == Decimal('925.0000')


@pytest.mark.django_db
def test_student_off_shelf_and_out_of_lab_checkout_lifecycle(usage_env):
    stud_c = auth_client(usage_env['student'])
    chem_c = auth_client(usage_env['chemist'])
    la_a_c = auth_client(usage_env['la_a'])
    bottle_a = usage_env['bottle_a']
    bottle_b = usage_env['bottle_b']
    expected_dt = (timezone.now() + datetime.timedelta(hours=4)).isoformat()

    # Out-of-lab checkout requires supervisor_name
    missing_sup = stud_c.post('/api/container-checkouts/', {
        'container': bottle_a.id,
        'removal_scope': 'out_of_lab',
        'destination_lab': usage_env['lab_b'].id,
        'destination_room': 'Polymer Lab B204',
        'keeping_spot': 'Fume Hood 2',
        'purpose': 'Polymer washing',
        'expected_return_at': expected_dt,
    }, format='json')
    assert missing_sup.status_code == 400

    # Valid non-controlled out_of_lab checkout succeeds immediately
    out_resp = stud_c.post('/api/container-checkouts/', {
        'container': bottle_a.id,
        'removal_scope': 'out_of_lab',
        'destination_lab': usage_env['lab_b'].id,
        'destination_room': 'Polymer Lab B204',
        'keeping_spot': 'Fume Hood 2',
        'supervisor_name': 'Prof. Perera',
        'purpose': 'Polymer washing',
        'expected_return_at': expected_dt,
    }, format='json')
    assert out_resp.status_code == 201
    assert out_resp.data['status'] == 'checked_out'
    chk_id = out_resp.data['id']

    # Bottle endpoint exposes active_checkout whereabouts; double checkout is blocked
    resolved = stud_c.get(f'/api/containers/resolve/{bottle_a.qr_token}/')
    assert resolved.data['active_checkout']['keeping_spot'] == 'Fume Hood 2'
    assert resolved.data['active_checkout']['supervisor_name'] == 'Prof. Perera'

    dup_chk = stud_c.post('/api/container-checkouts/', {
        'container': bottle_a.id,
        'removal_scope': 'within_lab',
        'destination_room': 'Bench 1',
        'keeping_spot': 'Bench 1',
        'purpose': 'Duplicate try',
        'expected_return_at': expected_dt,
    }, format='json')
    assert dup_chk.status_code == 400

    # Return bottle with 75 mL consumed while out -> deducts stock & clears active_checkout
    ret = stud_c.post(f'/api/container-checkouts/{chk_id}/return-bottle/', {
        'consumed_amount': '75',
        'consumed_unit': 'mL',
        'return_notes': 'Returned to Flammables cabinet',
    }, format='json')
    assert ret.status_code == 200
    assert ret.data['status'] == 'returned'
    assert ret.data['return_usage_log'] is not None
    bottle_a.refresh_from_db()
    assert bottle_a.current_quantity == Decimal('925.0000')
    assert stud_c.get(f'/api/containers/resolve/{bottle_a.qr_token}/').data['active_checkout'] is None

    # Controlled bottle removal requires Chemist confirmation
    ctrl_chk = stud_c.post('/api/container-checkouts/', {
        'container': bottle_b.id,
        'removal_scope': 'within_lab',
        'destination_room': 'Lab B Fume Hood',
        'keeping_spot': 'Hood 1',
        'purpose': 'Controlled synthesis',
        'expected_return_at': expected_dt,
        'upfront_amount': '5',
        'upfront_unit': 'g',
    }, format='json')
    assert ctrl_chk.status_code == 201
    assert ctrl_chk.data['status'] == 'pending_chemist'
    bottle_b.refresh_from_db()
    assert bottle_b.current_quantity == Decimal('100.0000')

    # Chemist approves controlled removal -> checks out bottle and deducts upfront 5g
    conf = chem_c.post(f'/api/container-checkouts/{ctrl_chk.data["id"]}/chemist-confirm/', {'note': 'Approved'}, format='json')
    assert conf.status_code == 200
    assert conf.data['status'] == 'checked_out'
    bottle_b.refresh_from_db()
    assert bottle_b.current_quantity == Decimal('95.0000')

    # Lab staff can return bottle on behalf of student
    staff_ret = la_a_c.post(f'/api/container-checkouts/{ctrl_chk.data["id"]}/return-bottle/', {'return_notes': 'Returned'}, format='json')
    # la_a is Lab A and bottle_b is Lab B -> 403; Chemist can return
    assert staff_ret.status_code == 403
    chem_ret = chem_c.post(f'/api/container-checkouts/{ctrl_chk.data["id"]}/return-bottle/', {'return_notes': 'Returned'}, format='json')
    assert chem_ret.status_code == 200
    assert chem_ret.data['status'] == 'returned'
