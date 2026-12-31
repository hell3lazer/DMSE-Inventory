from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class EquipmentAsset(models.Model):
    """Tracked non-chemical laboratory equipment/instrument asset."""

    STATUS_AVAILABLE = 'available'
    STATUS_CHECKED_OUT = 'checked_out'
    STATUS_MAINTENANCE = 'maintenance'
    STATUS_RETIRED = 'retired'
    STATUS_CHOICES = [
        (STATUS_AVAILABLE, 'Available'),
        (STATUS_CHECKED_OUT, 'Checked Out'),
        (STATUS_MAINTENANCE, 'Maintenance'),
        (STATUS_RETIRED, 'Retired'),
    ]

    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='equipment_assets')
    asset_tag = models.CharField(max_length=64, unique=True, blank=True)
    serial_number = models.CharField(max_length=120, blank=True, default='')
    lab = models.ForeignKey('labs.Lab', on_delete=models.PROTECT, related_name='equipment_assets')
    location = models.ForeignKey('labs.Location', on_delete=models.SET_NULL, null=True, blank=True, related_name='equipment_assets')
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_AVAILABLE, db_index=True)
    last_calibrated_date = models.DateField(null=True, blank=True)
    calibration_due_date = models.DateField(null=True, blank=True)
    maintenance_notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['asset_tag']

    def save(self, *args, **kwargs):
        if not self.asset_tag:
            idx = 1
            while True:
                candidate = f'DMSE-EQ-{idx:04d}'
                if not EquipmentAsset.objects.filter(asset_tag__iexact=candidate).exclude(pk=self.pk).exists():
                    self.asset_tag = candidate
                    break
                idx += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.asset_tag} - {self.item.name}'


class CheckoutRecord(models.Model):
    """Equipment / glassware borrowing and return lifecycle."""

    STATUS_REQUESTED = 'requested'
    STATUS_CHECKED_OUT = 'checked_out'
    STATUS_RETURNED = 'returned'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_REQUESTED, 'Requested'),
        (STATUS_CHECKED_OUT, 'Checked Out'),
        (STATUS_RETURNED, 'Returned'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    asset = models.ForeignKey(EquipmentAsset, on_delete=models.PROTECT, related_name='checkouts')
    borrower = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='equipment_checkouts')
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='issued_checkouts')
    returned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='received_returns')
    purpose = models.CharField(max_length=255)
    expected_return_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_REQUESTED, db_index=True)
    checked_out_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    condition_on_return = models.CharField(max_length=255, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['-created_at']
