import io
import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import AccountAuditLog, LabRole
from labs.models import Lab

User = get_user_model()


@pytest.fixture
def acct_env(db):
    lab_a = Lab.objects.create(code='LAB-A', name='Synthesis Lab')
    lab_b = Lab.objects.create(code='LAB-B', name='Polymer Lab')
    sa1 = User.objects.create_user('sa_one', 'sa1@uom.lk', 'StrongPass123!', is_sys_admin=True)
    sa2 = User.objects.create_user('sa_two', 'sa2@uom.lk', 'StrongPass123!', is_sys_admin=True)
    to_user = User.objects.create_user('to_one', 'to1@uom.lk', 'StrongPass123!')
    LabRole.objects.create(user=to_user, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)
    return {'lab_a': lab_a, 'lab_b': lab_b, 'sa1': sa1, 'sa2': sa2, 'to': to_user}


def _client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_sysadmin_single_account_create_auto_and_manual(acct_env):
    c = _client_for(acct_env['sa1'])

    # Requires at least one role
    bad = c.post('/api/users/', {
        'full_name': 'No Role User',
        'email': 'norole@uom.lk',
    }, format='json')
    assert bad.status_code == 400

    # Auto-generated username & random temp password for Chemist
    r_auto = c.post('/api/users/', {
        'full_name': 'Dr. Kamal Perera',
        'email': 'kamal@uom.lk',
        'student_or_staff_id': 'STF-10',
        'is_chemist': True,
    }, format='json')
    assert r_auto.status_code == 201, r_auto.data
    assert r_auto.data['is_chemist'] is True
    assert r_auto.data['must_change_password'] is True
    assert r_auto.data['temporary_password'] and len(r_auto.data['temporary_password']) >= 12
    assert AccountAuditLog.objects.filter(
        target_username=r_auto.data['username'],
        action=AccountAuditLog.ACTION_CREATED,
    ).exists()

    # Manual password for Technical Officer with lab role
    r_man = c.post('/api/users/', {
        'full_name': 'Nimal Silva',
        'email': 'nimal@uom.lk',
        'username': 'nimal_to',
        'password': 'CustomSecurePassword!99',
        'must_change_password': False,
        'lab_roles_input': [{'lab': acct_env['lab_a'].id, 'role': 'technical_officer'}],
    }, format='json')
    assert r_man.status_code == 201, r_man.data
    assert 'temporary_password' not in r_man.data
    assert r_man.data['must_change_password'] is False
    assert r_man.data['roles']['lab_roles'][0]['lab_code'] == 'LAB-A'
    assert r_man.data['roles']['lab_roles'][0]['role'] == 'technical_officer'

    # Technical Officer cannot call SysAdmin create endpoint
    to_c = _client_for(acct_env['to'])
    assert to_c.post('/api/users/', {
        'full_name': 'Blocked Staff',
        'email': 'blocked@uom.lk',
        'is_chemist': True,
    }, format='json').status_code == 403


@pytest.mark.django_db
def test_sysadmin_bulk_multi_role_csv_and_xlsx(acct_env):
    c = _client_for(acct_env['sa1'])

    # Template download works
    tpl = c.get('/api/users/bulk-provision/template/?output=xlsx')
    assert tpl.status_code == 200
    assert tpl['Content-Type'] == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

    # Bad lab code rolls back atomically
    bad_csv = (
        'full_name,email,is_chemist,lab_roles\n'
        'Good User,good@uom.lk,true,\n'
        'Bad Lab User,badlab@uom.lk,false,NO-SUCH-LAB:technical_officer\n'
    )
    bad_resp = c.post('/api/users/bulk-provision/', {'file': io.BytesIO(bad_csv.encode('utf-8'))}, format='multipart')
    assert bad_resp.status_code == 400
    assert bad_resp.data['error_count'] == 1
    assert not User.objects.filter(email='good@uom.lk').exists()

    # Valid XLSX dry-run + commit across multiple roles
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['full_name', 'email', 'username', 'student_or_staff_id', 'department', 'is_student', 'is_chemist', 'is_academic_staff', 'is_sys_admin', 'lab_roles'])
    ws.append(['Prof. Maya', 'maya@uom.lk', '', 'STF-20', 'DMSE', 'false', 'false', 'true', 'false', ''])
    ws.append(['Saman Perera', 'saman@uom.lk', 'saman_la', 'STF-21', 'DMSE', 'false', 'false', 'false', 'false', 'LAB-A:technical_officer;LAB-B:lab_attendant'])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    dry = c.post('/api/users/bulk-provision/?dry_run=true', {'file': buf}, format='multipart')
    assert dry.status_code == 200
    assert dry.data['valid_count'] == 2
    assert dry.data['error_count'] == 0
    assert not User.objects.filter(email='maya@uom.lk').exists()

    buf.seek(0)
    imp = c.post('/api/users/bulk-provision/', {'file': buf}, format='multipart')
    assert imp.status_code == 201, imp.data
    assert imp.data['created_count'] == 2
    assert len(imp.data['created']) == 2
    saman = User.objects.get(username='saman_la')
    assert saman.lab_roles.count() == 2
    assert AccountAuditLog.objects.filter(
        target_username='saman_la',
        action=AccountAuditLog.ACTION_CREATED,
        source=AccountAuditLog.SOURCE_BULK_IMPORT,
    ).exists()

    # TO forbidden from bulk-provision
    assert _client_for(acct_env['to']).post(
        '/api/users/bulk-provision/', {'file': io.BytesIO(bad_csv.encode('utf-8'))}, format='multipart'
    ).status_code == 403


@pytest.mark.django_db
def test_sysadmin_edit_guardrails_and_audit_logs(acct_env):
    c = _client_for(acct_env['sa1'])
    target = User.objects.create_user('edit_me', 'editme@uom.lk', 'StrongPass123!', is_student=True)

    # Edit profile + upgrade roles + sync lab roles
    r_upd = c.patch(f'/api/users/{target.id}/', {
        'first_name': 'Edited',
        'last_name': 'User',
        'department': 'Materials',
        'is_student': False,
        'is_chemist': True,
        'lab_roles_input': [{'lab': acct_env['lab_b'].id, 'role': 'lab_attendant'}],
    }, format='json')
    assert r_upd.status_code == 200, r_upd.data
    assert r_upd.data['is_chemist'] is True
    assert r_upd.data['is_student'] is False
    assert r_upd.data['roles']['lab_roles'][0]['lab_code'] == 'LAB-B'

    # Audit log recorded exact diff & never stores passwords
    logs_resp = c.get(f'/api/users/{target.id}/audit-logs/')
    assert logs_resp.status_code == 200
    assert len(logs_resp.data) == 1
    log = logs_resp.data[0]
    assert log['action'] == 'roles_changed'
    assert log['changes']['is_chemist'] == {'from': False, 'to': True}
    assert log['changes']['lab_roles'] == {'from': [], 'to': ['LAB-B:lab_attendant']}
    assert 'password' not in log['changes']

    # Self-deactivation, self-lock, self-demotion, self-delete are blocked
    assert c.patch(f'/api/users/{acct_env["sa1"].id}/', {'is_active': False}, format='json').status_code == 400
    assert c.patch(f'/api/users/{acct_env["sa1"].id}/', {'is_locked_by_admin': True}, format='json').status_code == 400
    assert c.patch(f'/api/users/{acct_env["sa1"].id}/', {'is_sys_admin': False}, format='json').status_code == 400
    assert c.delete(f'/api/users/{acct_env["sa1"].id}/').status_code == 400

    # Can demote sa2 while sa1 remains active
    assert c.patch(f'/api/users/{acct_env["sa2"].id}/', {'is_sys_admin': False, 'is_academic_staff': True}, format='json').status_code == 200

    # Verify global audit feed & TO forbidden
    global_audit = c.get('/api/users/audit-logs/')
    assert global_audit.status_code == 200
    assert global_audit.data['count'] >= 2
    assert _client_for(acct_env['to']).get('/api/users/audit-logs/').status_code == 403
    assert _client_for(acct_env['to']).patch(f'/api/users/{target.id}/', {'first_name': 'Hack'}, format='json').status_code == 403

    # Last active SysAdmin check: simulate sa1 being the ONLY active SysAdmin via a superuser-less API edit by another path
    # Using direct DB state: make sa2 inactive, add sa3 to test deleting sa3 then verify sa3 cannot be removed if alone
    sa_only = User.objects.create_user('sa_only', 'saonly@uom.lk', 'StrongPass123!', is_sys_admin=True)
    acct_env['sa1'].is_sys_admin = False
    acct_env['sa1'].save()
    acct_env['sa2'].is_active = False
    acct_env['sa2'].save()
    # Force an external superuser actor to test last-SysAdmin guard when target != actor
    su = User.objects.create_superuser('root_su', 'root@uom.lk', 'StrongPass123!')
    # Deactivating sa_only succeeds only while root_su counts as effective_sys_admin;
    # confirm sa1 can't lock/demote sa_only when su is disabled:
    su.is_active = False
    su.save()
    su_test_c = _client_for(su)
    assert su_test_c.patch(f'/api/users/{sa_only.id}/', {'is_active': False}, format='json').status_code == 400
    assert su_test_c.patch(f'/api/users/{sa_only.id}/', {'is_locked_by_admin': True}, format='json').status_code == 400
    assert su_test_c.delete(f'/api/users/{sa_only.id}/').status_code == 400
