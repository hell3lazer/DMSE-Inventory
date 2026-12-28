from django.db import migrations


def bind_qr_tokens_to_codes(apps, schema_editor):
    Container = apps.get_model('inventory', 'Container')
    existing_tokens = set(Container.objects.values_list('qr_token', flat=True))
    for c in Container.objects.all().order_by('id'):
        code = (c.container_code or '').strip()
        if not code or c.qr_token == code:
            continue
        if code not in existing_tokens:
            existing_tokens.discard(c.qr_token)
            c.qr_token = code
            c.save(update_fields=['qr_token'])
            existing_tokens.add(code)


class Migration(migrations.Migration):
    dependencies = [
        ('inventory', '0002_container_custom_qr_url_and_more'),
    ]

    operations = [
        migrations.RunPython(bind_qr_tokens_to_codes, migrations.RunPython.noop),
    ]
