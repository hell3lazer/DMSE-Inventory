import io
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import LabRole
from labs.models import CabinetType, Lab, Location

User = get_user_model()


def auth_client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def seed_labs(db):
    lab_a = Lab.objects.create(code='LAB-A', name='Materials Synthesis Lab')
    lab_b = Lab.objects.create(code='LAB-B', name='Polymer Characterization Lab')
    cab = CabinetType.objects.create(code='FLAM', name='Flammables Cabinet')
    return lab_a, lab_b, cab


@pytest.fixture
def role_users(db, seed_labs):
    lab_a, lab_b, _ = seed_labs
    sys_admin = User.objects.create_user('sysadmin', 'sys@uni.edu', 'StrongPass123!', is_sys_admin=True)
    chemist = User.objects.create_user('chemist', 'chem@uni.edu', 'StrongPass123!', is_chemist=True)
    academic = User.objects.create_user('prof', 'prof@uni.edu', 'StrongPass123!', is_academic_staff=True)
    student = User.objects.create_user('stud1', 'stud1@uni.edu', 'StrongPass123!', is_student=True)
    to_a = User.objects.create_user('to_a', 'toa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=to_a, lab=lab_a, role=LabRole.ROLE_TECHNICAL_OFFICER)
    la_a = User.objects.create_user('la_a', 'laa@uni.edu', 'StrongPass123!')
    LabRole.objects.create(user=la_a, lab=lab_a, role=LabRole.ROLE_LAB_ATTENDANT)
    return {
        'sys_admin': sys_admin,
        'chemist': chemist,
        'academic': academic,
        'student': student,
        'to_a': to_a,
        'la_a': la_a,
    }


@pytest.mark.django_db
def test_jwt_login_and_forced_first_login_password_change(seed_labs):
    client = APIClient()
    user = User.objects.create_user(
        'newstudent',
        'newstudent@uni.edu',
        'TempPass#98765',
        is_student=True,
        must_change_password=True,
    )
    login_resp = client.post('/api/auth/login/', {'username': 'newstudent', 'password': 'TempPass#98765'})
    assert login_resp.status_code == 200
    access = login_resp.data['access']
    assert login_resp.data['user']['must_change_password'] is True

    client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    # /api/auth/me/ is allowed while must_change_password is True
    assert client.get('/api/auth/me/').status_code == 200
    # Regular endpoints are blocked until password is changed
    blocked = client.get('/api/labs/')
    assert blocked.status_code == 403
    assert blocked.data['code'] == 'password_change_required'

    # Change password
    chg = client.post(
        '/api/auth/change-password/',
        {'old_password': 'TempPass#98765', 'new_password': 'MyNewSecurePassword!42'},
    )
    assert chg.status_code == 200
    user.refresh_from_db()
    assert user.must_change_password is False

    # Now regular endpoints succeed
    assert client.get('/api/labs/').status_code == 200


@pytest.mark.django_db
def test_student_provisioning_single_bulk_pdf_and_reset(role_users):
    to_client = auth_client(role_users['to_a'])

    # Single student provision
    resp = to_client.post('/api/users/students/provision/', {
        'full_name': 'Alice Fernando',
        'email': 'alice@uni.edu',
        'student_or_staff_id': 'S1001',
    })
    assert resp.status_code == 201
    temp_pw = resp.data['temporary_password']
    assert len(temp_pw) >= 12
    assert resp.data['user']['must_change_password'] is True
    assert resp.data['user']['is_student'] is True
    alice_id = resp.data['user']['id']

    # Bulk CSV dry run + actual import
    csv_content = (
        'name,student_id,email\n'
        'Bob Perera,S1002,bob@uni.edu\n'
        'Carol Silva,S1003,carol@uni.edu\n'
        'Duplicate Alice,S1004,alice@uni.edu\n'
    )
    dry = to_client.post(
        '/api/users/students/bulk-import/?dry_run=true',
        {'file': io.BytesIO(csv_content.encode('utf-8'))},
        format='multipart',
    )
    assert dry.status_code == 200
    assert dry.data['valid_count'] == 2
    assert dry.data['error_count'] == 1

    imp = to_client.post(
        '/api/users/students/bulk-import/',
        {'file': io.BytesIO(csv_content.encode('utf-8'))},
        format='multipart',
    )
    assert imp.status_code == 201
    assert imp.data['created_count'] == 2
    assert len(imp.data['created'][0]['temporary_password']) >= 12

    # Printable credential slips PDF
    pdf_resp = to_client.post(
        '/api/users/credential-slips/',
        {'credentials': imp.data['created']},
        format='json',
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp['Content-Type'] == 'application/pdf'
    assert pdf_resp.content.startswith(b'%PDF')

    # TO can reset student password
    reset = to_client.post(f'/api/users/{alice_id}/reset-password/')
    assert reset.status_code == 200
    assert reset.data['temporary_password'] != temp_pw
    assert reset.data['must_change_password'] is True

    # TO cannot reset Chemist password (nor even see Chemist in TO queryset)
    chemist_id = role_users['chemist'].id
    assert to_client.post(f'/api/users/{chemist_id}/reset-password/').status_code in (403, 404)

    # Student, Lab Attendant, Chemist, Academic Staff cannot provision students
    for forbidden_key in ('student', 'la_a', 'chemist', 'academic'):
        c = auth_client(role_users[forbidden_key])
        assert c.post('/api/users/students/provision/', {
            'full_name': 'Blocked User',
            'email': f'{forbidden_key}_x@uni.edu',
        }).status_code == 403


@pytest.mark.django_db
def test_multi_role_additive_union_and_lab_permissions(seed_labs, role_users):
    lab_a, lab_b, cab = seed_labs
    # Lab creation: Sys Admin only
    assert auth_client(role_users['chemist']).post('/api/labs/', {'code': 'LAB-C', 'name': 'Lab C'}).status_code == 403
    assert auth_client(role_users['to_a']).post('/api/labs/', {'code': 'LAB-C', 'name': 'Lab C'}).status_code == 403
    assert auth_client(role_users['sys_admin']).post('/api/labs/', {'code': 'LAB-C', 'name': 'Lab C'}).status_code == 201

    # TO for Lab A can create Location in Lab A, forbidden in Lab B
    to_client = auth_client(role_users['to_a'])
    assert to_client.post('/api/locations/', {
        'lab': lab_a.id, 'cabinet_type': cab.id, 'code': 'CAB-1', 'name': 'Flam Cab 1'
    }).status_code == 201
    assert to_client.post('/api/locations/', {
        'lab': lab_b.id, 'cabinet_type': cab.id, 'code': 'CAB-2', 'name': 'Flam Cab 2'
    }).status_code == 403

    # Grant same user Lab Attendant in Lab B + Technical Officer in Lab B -> additive union grants Lab B location creation
    LabRole.objects.create(user=role_users['to_a'], lab=lab_b, role=LabRole.ROLE_LAB_ATTENDANT)
    assert to_client.post('/api/locations/', {
        'lab': lab_b.id, 'cabinet_type': cab.id, 'code': 'CAB-2', 'name': 'Flam Cab 2'
    }).status_code == 403
    LabRole.objects.create(user=role_users['to_a'], lab=lab_b, role=LabRole.ROLE_TECHNICAL_OFFICER)
    assert to_client.post('/api/locations/', {
        'lab': lab_b.id, 'cabinet_type': cab.id, 'code': 'CAB-2', 'name': 'Flam Cab 2'
    }).status_code == 201

    # Grant Chemist role to a user who also has LabRole -> union works
    role_users['la_a'].is_chemist = True
    role_users['la_a'].save()
    la_chem = auth_client(role_users['la_a'])
    assert la_chem.post('/api/cabinet-types/', {'code': 'CORR', 'name': 'Corrosives Cabinet'}).status_code == 201
