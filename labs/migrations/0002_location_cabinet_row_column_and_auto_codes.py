from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('labs', '0001_initial'),
    ]

    operations = [
        migrations.RenameField(
            model_name='location',
            old_name='room',
            new_name='row',
        ),
        migrations.RenameField(
            model_name='location',
            old_name='shelf',
            new_name='column',
        ),
        migrations.RenameField(
            model_name='historicallocation',
            old_name='room',
            new_name='row',
        ),
        migrations.RenameField(
            model_name='historicallocation',
            old_name='shelf',
            new_name='column',
        ),
        migrations.AlterField(
            model_name='cabinettype',
            name='code',
            field=models.CharField(blank=True, max_length=32, unique=True),
        ),
        migrations.AlterField(
            model_name='historicalcabinettype',
            name='code',
            field=models.CharField(blank=True, db_index=True, max_length=32),
        ),
        migrations.AlterField(
            model_name='location',
            name='code',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AlterField(
            model_name='historicallocation',
            name='code',
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
