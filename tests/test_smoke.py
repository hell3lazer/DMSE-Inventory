import pytest
from django.core.management import call_command
from django.urls import reverse

from accounts.models import User
from inventory.models import Container


@pytest.mark.django_db
def test_health_endpoint(client):
    resp = client.get(reverse('api-health'))
    assert resp.status_code == 200
    data = resp.json()
    assert data['status'] == 'ok'
    assert data['service'] == 'DMSE Inventory'


@pytest.mark.django_db
def test_openapi_schema_loads(client):
    resp = client.get(reverse('schema'))
    assert resp.status_code == 200


@pytest.mark.django_db
def test_spa_routes_and_demo_seed(client):
    call_command('seed_dmse_demo')
    assert User.objects.filter(username='chemist', is_chemist=True).exists()
    assert Container.objects.count() >= 2

    resp = client.get('/')
    assert resp.status_code == 200
    assert b'DMSE Inventory' in resp.content

    token = Container.objects.first().qr_token
    deep = client.get(f'/q/{token}')
    assert deep.status_code == 200

    # Root PWA manifest & service worker files serve directly without SPA HTML fallback
    manifest = client.get('/manifest.webmanifest')
    assert manifest.status_code == 200
    assert b'DMSE Inventory' in b''.join(manifest.streaming_content)
    sw = client.get('/sw.js')
    assert sw.status_code == 200
    list(sw.streaming_content)
