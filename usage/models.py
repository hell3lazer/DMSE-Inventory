import uuid

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class UsageLog(models.Model):
    """Chemical consumption entry created by students or staff."""

    STATUS_PENDING_CHEMIST = 'pending_chemist'
    STATUS_SUBMITTED = 'submitted'
    STATUS_VERIFIED = 'verified'
    STATUS_CORRECTED = 'corrected'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING_CHEMIST, 'Pending Chemist Confirmation'),
        (STATUS_SUBMITTED, 'Submitted'),
        (STATUS_VERIFIED, 'Verified'),
        (STATUS_CORRECTED, 'Corrected'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='usage_logs',
    )
    container = models.ForeignKey(
        'inventory.Container',
        on_delete=models.PROTECT,
        related_name='usage_logs',
    )
    amount_entered = models.DecimalField(max_digits=14, decimal_places=4)
    unit_entered = models.CharField(max_length=16)
    amount_container_unit = models.DecimalField(max_digits=14, decimal_places=4)
    corrected_amount_container_unit = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    purpose = models.CharField(max_length=255)
    notes = models.TextField(blank=True, default='')
    client_uuid = models.UUIDField(default=uuid.uuid4, unique=True)

    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_SUBMITTED, db_index=True)
    is_controlled_snapshot = models.BooleanField(default=False)
    warning_flags = models.JSONField(default=list, blank=True)

    chemist_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chemist_confirmed_logs',
    )
    chemist_confirmed_at = models.DateTimeField(null=True, blank=True)
    chemist_note = models.TextField(blank=True, default='')

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_usage_logs',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.user.username} used {self.amount_entered} {self.unit_entered} of {self.container.container_code} ({self.status})'


class ContainerCheckout(models.Model):
    """Active off-shelf / out-of-lab bottle removal and return tracking."""

    SCOPE_WITHIN_LAB = 'within_lab'
    SCOPE_OUT_OF_LAB = 'out_of_lab'
    SCOPE_CHOICES = [
        (SCOPE_WITHIN_LAB, 'Off-shelf (within lab)'),
        (SCOPE_OUT_OF_LAB, 'Out of lab'),
    ]

    STATUS_PENDING_CHEMIST = 'pending_chemist'
    STATUS_CHECKED_OUT = 'checked_out'
    STATUS_RETURNED = 'returned'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING_CHEMIST, 'Pending Chemist Confirmation'),
        (STATUS_CHECKED_OUT, 'Checked Out / Off-Shelf'),
        (STATUS_RETURNED, 'Returned'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    container = models.ForeignKey(
        'inventory.Container',
        on_delete=models.PROTECT,
        related_name='checkouts',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='container_checkouts',
    )
    client_uuid = models.UUIDField(default=uuid.uuid4, unique=True)

    removal_scope = models.CharField(max_length=20, choices=SCOPE_CHOICES, default=SCOPE_WITHIN_LAB, db_index=True)
    destination_lab = models.ForeignKey(
        'labs.Lab',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='incoming_checkouts',
    )
    destination_room = models.CharField(max_length=160)
    keeping_spot = models.CharField(max_length=160)
    supervisor_name = models.CharField(max_length=160, blank=True, default='')
    purpose = models.CharField(max_length=255)
    expected_return_at = models.DateTimeField(db_index=True)

    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_CHECKED_OUT, db_index=True)
    is_controlled_snapshot = models.BooleanField(default=False)

    upfront_usage_log = models.ForeignKey(
        UsageLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='upfront_checkouts',
    )
    return_usage_log = models.ForeignKey(
        UsageLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='return_checkouts',
    )

    checked_out_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    returned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='processed_container_returns',
    )
    return_notes = models.TextField(blank=True, default='')

    chemist_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chemist_confirmed_checkouts',
    )
    chemist_confirmed_at = models.DateTimeField(null=True, blank=True)
    chemist_note = models.TextField(blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['-created_at', '-id']

    @property
    def is_overdue(self) -> bool:
        from django.utils import timezone
        return bool(self.status == self.STATUS_CHECKED_OUT and self.expected_return_at and self.expected_return_at < timezone.now())

    def __str__(self):
        return f'{self.container.container_code} -> {self.destination_room} ({self.status})'
