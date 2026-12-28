from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class Notification(models.Model):
    CAT_CONTROLLED = 'controlled_request'
    CAT_USAGE_REVIEW = 'usage_review'
    CAT_LOW_STOCK = 'low_stock'
    CAT_EXPIRY = 'expiry_alert'
    CAT_SDS = 'sds_outdated'
    CAT_SYSTEM = 'system'
    CATEGORY_CHOICES = [
        (CAT_CONTROLLED, 'Controlled Chemical Request'),
        (CAT_USAGE_REVIEW, 'Usage Review'),
        (CAT_LOW_STOCK, 'Low Stock'),
        (CAT_EXPIRY, 'Expiry Alert'),
        (CAT_SDS, 'SDS Outdated'),
        (CAT_SYSTEM, 'System'),
    ]

    SEV_INFO = 'info'
    SEV_WARNING = 'warning'
    SEV_CRITICAL = 'critical'
    SEVERITY_CHOICES = [
        (SEV_INFO, 'Info'),
        (SEV_WARNING, 'Warning'),
        (SEV_CRITICAL, 'Critical'),
    ]

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    category = models.CharField(max_length=32, choices=CATEGORY_CHOICES, default=CAT_SYSTEM)
    severity = models.CharField(max_length=16, choices=SEVERITY_CHOICES, default=SEV_INFO)
    title = models.CharField(max_length=160)
    message = models.TextField()
    link_path = models.CharField(max_length=255, blank=True, default='')
    dedupe_key = models.CharField(max_length=160, blank=True, default='', db_index=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'[{self.severity}] {self.recipient.username}: {self.title}'


class StockTake(models.Model):
    """Lab cycle-count / stock-take audit session."""

    STATUS_DRAFT = 'draft'
    STATUS_SIGNED_OFF = 'signed_off'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Draft'),
        (STATUS_SIGNED_OFF, 'Signed Off'),
    ]

    lab = models.ForeignKey('labs.Lab', on_delete=models.PROTECT, related_name='stock_takes')
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='started_stock_takes',
    )
    signed_off_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='signed_off_stock_takes',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    notes = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(auto_now_add=True)
    signed_off_at = models.DateTimeField(null=True, blank=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'StockTake #{self.pk} - {self.lab.code} ({self.status})'


class StockTakeLine(models.Model):
    stock_take = models.ForeignKey(StockTake, on_delete=models.CASCADE, related_name='lines')
    container = models.ForeignKey('inventory.Container', on_delete=models.PROTECT, related_name='stock_take_lines')
    system_quantity = models.DecimalField(max_digits=14, decimal_places=4)
    counted_quantity = models.DecimalField(max_digits=14, decimal_places=4)
    unit = models.CharField(max_length=16)
    note = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['stock_take', 'container'], name='unique_stocktake_container'),
        ]
