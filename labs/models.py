from django.db import models
from simple_history.models import HistoricalRecords


class Lab(models.Model):
    """A teaching or research laboratory within the department."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=150)
    building = models.CharField(max_length=100, blank=True, default='')
    floor = models.CharField(max_length=32, blank=True, default='')
    room = models.CharField(max_length=64, blank=True, default='')
    description = models.TextField(blank=True, default='')
    incharge_name = models.CharField(max_length=120, blank=True, default='')
    incharge_email = models.EmailField(blank=True, default='')
    incharge_phone = models.CharField(max_length=32, blank=True, default='')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['code', 'name']

    def __str__(self):
        return f'{self.code} - {self.name}'


class CabinetType(models.Model):
    """Storage cabinet/environment classification used for compatibility rules."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Location(models.Model):
    """Specific shelf/cabinet/fridge storage location inside a lab."""

    lab = models.ForeignKey(Lab, on_delete=models.CASCADE, related_name='locations')
    cabinet_type = models.ForeignKey(
        CabinetType,
        on_delete=models.PROTECT,
        related_name='locations',
    )
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=150)
    room = models.CharField(max_length=64, blank=True, default='')
    cabinet = models.CharField(max_length=64, blank=True, default='')
    shelf = models.CharField(max_length=64, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['lab__code', 'code', 'name']
        constraints = [
            models.UniqueConstraint(fields=['lab', 'code'], name='unique_lab_location_code'),
        ]

    def __str__(self):
        return f'{self.lab.code} / {self.name}'
