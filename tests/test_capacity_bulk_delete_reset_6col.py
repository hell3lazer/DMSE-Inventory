from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from inventory.models import ChemicalProfile, Container, Item, LedgerEntry, Supplier
from labs.models import CabinetType, Lab, Location
from usage.models import UsageLog

User = get_user_model()


@pytest.fixture
def env(db):
    admin = User.objects.create_superuser(username='sysadmin_m', email='sysm@uom.lk', password='AdminPassword123!')
    admin.is_sys_admin = True
    admin.save()

    chemist = User.objects.create_user(username='chem_m', email='chemm@uom.lk', password='Password123!', is_chemist=True)
    student = User.objects.create_user(username='stud_m', email='studm@uom.lk', password='Password123!', is_student=True)

    lab = Lab.objects.create(code='DMSE-ANA', name='Analytical Lab')
    cab = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    loc = Location.objects.create(lab=lab, cabinet_type=cab, code='ANA-01', name='Cabinet A1')
    sup = Supplier.objects.create(name='Sigma-Aldrich')

    to_user = User.objects.create_user(username='to_m', email='tom@uom.lk', password='Password123!')
    LabRole.objects.create(user=to_user, lab=lab, role=LabRole.ROLE_TECHNICAL_OFFICER)

    item = Item.objects.create(name='Acetone AR', item_type=Item.TYPE_CHEMICAL, default_unit='mL')
    ChemicalProfile.objects.create(item=item, cas_number='67-64-1')

    return {
        'admin': admin,
        'chemist': chemist,
        'student': student,
        'to_user': to_user,
        'lab': lab,
        'cab': cab,
        'loc': loc,
        'sup': sup,
        'item': item,
    }


def _cli(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_capacity_500_plus_qr_batch_preserves_existing_and_ordering(env):
    cli = _cli(env['chemist'])
    existing = Container.objects.create(
        item=env['item'],
        lab=env['lab'],
        location=env['loc'],
        initial_quantity=Decimal('2500'),
        current_quantity=Decimal('2500'),
        unit='mL',
    )
    assert existing.container_code == 'DMSE-CH-000001'

    # Generate 500 blank unassigned QRs in a single batch
    r_batch = cli.post(
        '/api/containers/preprint-batch/?output=json',
        {'count': 500, 'prefix': 'DMSE-CH'},
        format='json',
    )
    assert r_batch.status_code == 201, r_batch.data
    assert r_batch.data['count'] == 500
    assert Container.objects.count() == 501

    # Default listing must show ALL 501 records without 50-row cap, with existing bottle FIRST
    r_list = cli.get('/api/containers/?page_size=1000')
    assert r_list.status_code == 200
    assert r_list.data['count'] == 501
    assert len(r_list.data['results']) == 501
    assert r_list.data['results'][0]['container_code'] == 'DMSE-CH-000001'
    assert r_list.data['results'][0]['item_name'] == 'Acetone AR'
    assert r_list.data['results'][500]['container_code'] == 'DMSE-CH-000501'


@pytest.mark.django_db
def test_six_column_qr_label_presets(env, monkeypatch):
    from reportlab.pdfgen import canvas as rl_canvas

    drawn = []
    orig = rl_canvas.Canvas.drawCentredString
    monkeypatch.setattr(rl_canvas.Canvas, 'drawCentredString', lambda self, x, y, t, *a, **kw: (drawn.append(str(t)), orig(self, x, y, t, *a, **kw))[1])

    cli = _cli(env['chemist'])
    r_batch = cli.post('/api/containers/preprint-batch/?output=json', {'count': 10}, format='json')
    ids = [c['id'] for c in r_batch.data['containers']]

    for preset in ('a4_6x13', 'a4_6x16'):
        drawn.clear()
        r = cli.post(
            '/api/containers/labels/pdf/',
            {'container_ids': ids, 'preset': preset, 'start_offset': 4},
            format='json',
        )
        assert r.status_code == 200
        assert r['Content-Type'] == 'application/pdf'
        assert r.content.startswith(b'%PDF-')
        assert len(drawn) == 10


@pytest.mark.django_db
def test_bulk_delete_safe_retire_and_force_cascade_and_rbac(env):
    admin_cli = _cli(env['admin'])
    chem_cli = _cli(env['chemist'])

    # Clean unassigned container
    c_clean = Container.objects.create(status=Container.STATUS_UNASSIGNED)
    # Protected container with ledger + usage log
    c_prot = Container.objects.create(
        item=env['item'],
        lab=env['lab'],
        location=env['loc'],
        initial_quantity=Decimal('500'),
        current_quantity=Decimal('500'),
        unit='mL',
    )
    LedgerEntry.objects.create(
        container=c_prot,
        entry_type=LedgerEntry.ENTRY_RECEIVE,
        delta_quantity=Decimal('500'),
        before_quantity=Decimal('0'),
        after_quantity=Decimal('500'),
        unit='mL',
        actor=env['admin'],
    )
    UsageLog.objects.create(
        user=env['student'],
        container=c_prot,
        amount_entered=Decimal('10'),
        unit_entered='mL',
        amount_container_unit=Decimal('10'),
        purpose='test',
    )

    # Non-SysAdmin cannot use force_cascade
    r_forbid = chem_cli.post(
        '/api/system/bulk-delete/',
        {'entity': 'containers', 'ids': [c_prot.id], 'force_cascade': True},
        format='json',
    )
    assert r_forbid.status_code == 403

    # Non-SysAdmin cannot bulk delete labs or users
    assert chem_cli.post('/api/system/bulk-delete/', {'entity': 'labs', 'ids': [env['lab'].id]}, format='json').status_code == 403
    assert chem_cli.post('/api/system/bulk-delete/', {'entity': 'users', 'ids': [env['student'].id]}, format='json').status_code == 403

    # Safe bulk delete: c_clean deleted, c_prot auto-disposed (retired)
    r_safe = chem_cli.post(
        '/api/system/bulk-delete/',
        {'entity': 'containers', 'ids': [c_clean.id, c_prot.id], 'force_cascade': False},
        format='json',
    )
    assert r_safe.status_code == 200
    assert r_safe.data['deleted_count'] == 1
    assert r_safe.data['retired_count'] == 1
    assert not Container.objects.filter(pk=c_clean.id).exists()
    c_prot.refresh_from_db()
    assert c_prot.status == Container.STATUS_DISPOSED

    # SysAdmin force_cascade permanently deletes c_prot and its logs
    r_force = admin_cli.post(
        '/api/system/bulk-delete/',
        {'entity': 'containers', 'ids': [c_prot.id], 'force_cascade': True},
        format='json',
    )
    assert r_force.status_code == 200
    assert r_force.data['deleted_count'] == 1
    assert not Container.objects.filter(pk=c_prot.id).exists()

    # Self-delete guard for SysAdmin
    r_self = admin_cli.post(
        '/api/system/bulk-delete/',
        {'entity': 'users', 'ids': [env['admin'].id]},
        format='json',
    )
    assert r_self.status_code == 200
    assert r_self.data['deleted_count'] == 0
    assert r_self.data['skipped_count'] == 1
    assert User.objects.filter(pk=env['admin'].id).exists()


@pytest.mark.django_db
def test_database_reset_safeguards_and_scopes(env):
    admin_cli = _cli(env['admin'])
    chem_cli = _cli(env['chemist'])

    Container.objects.create(
        item=env['item'],
        lab=env['lab'],
        location=env['loc'],
        initial_quantity=Decimal('100'),
        current_quantity=Decimal('100'),
        unit='mL',
    )

    # Non-SysAdmin rejected
    r_non = chem_cli.post(
        '/api/system/database-reset/',
        {'scope': 'inventory_and_logs', 'confirm_phrase': 'PURGE DATABASE', 'password': 'Password123!'},
        format='json',
    )
    assert r_non.status_code == 403

    # Wrong phrase rejected
    r_phrase = admin_cli.post(
        '/api/system/database-reset/',
        {'scope': 'inventory_and_logs', 'confirm_phrase': 'wrong', 'password': 'AdminPassword123!'},
        format='json',
    )
    assert r_phrase.status_code == 400

    # Wrong password rejected
    r_pw = admin_cli.post(
        '/api/system/database-reset/',
        {'scope': 'inventory_and_logs', 'confirm_phrase': 'PURGE DATABASE', 'password': 'badpassword'},
        format='json',
    )
    assert r_pw.status_code == 403

    # Scope 1: inventory_and_logs keeps users, labs, locations
    r_inv = admin_cli.post(
        '/api/system/database-reset/',
        {'scope': 'inventory_and_logs', 'confirm_phrase': 'PURGE DATABASE', 'password': 'AdminPassword123!'},
        format='json',
    )
    assert r_inv.status_code == 200
    assert Container.objects.count() == 0
    assert Item.objects.count() == 0
    assert Supplier.objects.count() == 0
    assert Lab.objects.count() == 1
    assert Location.objects.count() == 1
    assert User.objects.count() == 4

    # Scope 2: full_factory_reset keeps ONLY current SysAdmin account
    r_full = admin_cli.post(
        '/api/system/database-reset/',
        {'scope': 'full_factory_reset', 'confirm_phrase': 'PURGE DATABASE', 'password': 'AdminPassword123!'},
        format='json',
    )
    assert r_full.status_code == 200
    assert Lab.objects.count() == 0
    assert Location.objects.count() == 0
    assert CabinetType.objects.count() == 0
    assert list(User.objects.values_list('username', flat=True)) == ['sysadmin_m']
