from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import LabRole
from compliance.models import Notification
from inventory.models import Container, LedgerEntry
from inventory.services import apply_container_delta, convert_quantity
from .models import ContainerCheckout, UsageLog

User = get_user_model()


def _notify_chemists_for_controlled_log(log: UsageLog):
    chemists = User.objects.filter(is_active=True, is_chemist=True)
    notifications = [
        Notification(
            recipient=chem,
            category=Notification.CAT_CONTROLLED,
            severity=Notification.SEV_WARNING,
            title=f'Controlled Chemical Request: {log.container.item.name}',
            message=(
                f'{log.user.get_full_name() or log.user.username} requested '
                f'{log.amount_entered:g} {log.unit_entered} from {log.container.container_code} '
                f'({log.container.lab.code}). Purpose: {log.purpose}'
            ),
            link_path='/controlled-confirmations',
        )
        for chem in chemists
    ]
    if notifications:
        Notification.objects.bulk_create(notifications)


@transaction.atomic
def submit_usage_log(
    *,
    user,
    container_id: int,
    amount: Decimal,
    unit: str,
    purpose: str,
    notes: str = '',
    client_uuid=None,
) -> tuple[UsageLog, bool]:
    """Create a usage log; deduct immediately unless controlled (pending_chemist)."""
    if client_uuid is not None:
        existing = UsageLog.objects.select_related('container', 'container__item', 'container__lab').filter(
            client_uuid=client_uuid
        ).first()
        if existing:
            if existing.user_id != user.id:
                raise ValidationError('Duplicate client_uuid belongs to another user.')
            return existing, True

    amount = Decimal(amount)
    if amount <= 0:
        raise ValidationError('Usage amount must be greater than zero.')

    container = Container.objects.select_for_update().select_related(
        'item', 'item__chemical_profile', 'lab'
    ).get(pk=container_id)

    if container.status == Container.STATUS_UNASSIGNED or not container.item_id:
        raise ValidationError('This pre-printed QR container is not linked to a chemical yet.')
    if container.status == Container.STATUS_DISPOSED:
        raise ValidationError('Cannot log usage against a disposed container.')
    if container.status == Container.STATUS_QUARANTINED:
        raise ValidationError('Cannot log usage against a quarantined container.')

    profile = getattr(container.item, 'chemical_profile', None)
    density = profile.density_g_per_ml if profile else None
    amount_container_unit = convert_quantity(amount, unit, container.unit, density_g_per_ml=density)

    if amount_container_unit <= 0:
        raise ValidationError('Converted usage amount must be greater than zero.')
    if amount_container_unit > container.current_quantity:
        raise ValidationError(
            f'Insufficient stock in {container.container_code}: '
            f'available {container.current_quantity} {container.unit}, requested {amount_container_unit} {container.unit}.'
        )

    warnings = []
    if container.is_expired:
        warnings.append('expired_bottle')

    is_controlled = bool(profile and profile.is_controlled)
    initial_status = UsageLog.STATUS_PENDING_CHEMIST if is_controlled else UsageLog.STATUS_SUBMITTED

    log_kwargs = dict(
        user=user,
        container=container,
        amount_entered=amount,
        unit_entered=unit,
        amount_container_unit=amount_container_unit,
        purpose=purpose.strip(),
        notes=notes.strip(),
        status=initial_status,
        is_controlled_snapshot=is_controlled,
        warning_flags=warnings,
    )
    if client_uuid is not None:
        log_kwargs['client_uuid'] = client_uuid

    log = UsageLog.objects.create(**log_kwargs)

    if is_controlled:
        _notify_chemists_for_controlled_log(log)
    else:
        apply_container_delta(
            container_id=container.id,
            delta=-amount_container_unit,
            entry_type=LedgerEntry.ENTRY_USE,
            actor=user,
            source_reference=f'usage_log:{log.id}',
            note=f'{purpose.strip()}',
        )

    return log, False


@transaction.atomic
def chemist_decide_controlled_log(*, log_id: int, chemist, approve: bool, note: str = '') -> UsageLog:
    if not (chemist.is_chemist or chemist.effective_sys_admin):
        raise PermissionDenied('Only a Chemist or Sys Admin can confirm or reject controlled chemical logs.')
    log = UsageLog.objects.select_for_update().select_related('container', 'container__item', 'user').get(pk=log_id)
    if log.status != UsageLog.STATUS_PENDING_CHEMIST:
        raise ValidationError(f'Usage log is "{log.status}", not pending Chemist confirmation.')

    now = timezone.now()
    log.chemist_confirmed_by = chemist
    log.chemist_confirmed_at = now
    log.chemist_note = note.strip()

    if approve:
        apply_container_delta(
            container_id=log.container_id,
            delta=-log.amount_container_unit,
            entry_type=LedgerEntry.ENTRY_USE,
            actor=chemist,
            source_reference=f'usage_log:{log.id}',
            note=f'Chemist confirmed controlled usage for {log.user.username}: {log.purpose}',
        )
        log.status = UsageLog.STATUS_SUBMITTED
        notif_title = f'Controlled Usage Confirmed: {log.container.item.name}'
        notif_msg = f'Your request for {log.amount_entered:g} {log.unit_entered} was confirmed by {chemist.username}.'
        notif_sev = Notification.SEV_INFO
    else:
        log.status = UsageLog.STATUS_REJECTED
        notif_title = f'Controlled Usage Rejected: {log.container.item.name}'
        notif_msg = f'Your request for {log.amount_entered:g} {log.unit_entered} was rejected. {note}'.strip()
        notif_sev = Notification.SEV_WARNING

    log.save(update_fields=['status', 'chemist_confirmed_by', 'chemist_confirmed_at', 'chemist_note', 'updated_at'])
    Notification.objects.create(
        recipient=log.user,
        category=Notification.CAT_CONTROLLED,
        severity=notif_sev,
        title=notif_title,
        message=notif_msg,
        link_path='/my-logs',
    )
    return log


@transaction.atomic
def review_usage_log(
    *,
    log_id: int,
    reviewer,
    decision: str,
    corrected_amount: Decimal | None = None,
    corrected_unit: str | None = None,
    note: str = '',
) -> UsageLog:
    log = UsageLog.objects.select_for_update().select_related(
        'container', 'container__item', 'container__item__chemical_profile', 'user'
    ).get(pk=log_id)

    if not reviewer.can_review_lab(log.container.lab_id):
        raise PermissionDenied('You do not have permission to review usage logs for this lab.')

    if log.status != UsageLog.STATUS_SUBMITTED:
        raise ValidationError(f'Only submitted logs can be reviewed (current status: {log.status}).')

    now = timezone.now()
    log.reviewed_by = reviewer
    log.reviewed_at = now
    log.review_note = note.strip()

    if decision == 'verify':
        log.status = UsageLog.STATUS_VERIFIED
        log.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_note', 'updated_at'])
        return log

    if decision == 'reject':
        apply_container_delta(
            container_id=log.container_id,
            delta=log.amount_container_unit,
            entry_type=LedgerEntry.ENTRY_REVERSAL,
            actor=reviewer,
            source_reference=f'usage_log:{log.id}',
            note=note.strip() or f'Rejected usage log #{log.id}',
            allow_if_quarantined=True,
        )
        log.status = UsageLog.STATUS_REJECTED
        log.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_note', 'updated_at'])
        Notification.objects.create(
            recipient=log.user,
            category=Notification.CAT_USAGE_REVIEW,
            severity=Notification.SEV_WARNING,
            title=f'Usage Log Rejected: {log.container.item.name}',
            message=f'Your log on {log.container.container_code} was rejected by {reviewer.username}. {note}'.strip(),
            link_path='/my-logs',
        )
        return log

    if decision == 'correct':
        if corrected_amount is None or Decimal(corrected_amount) <= 0:
            raise ValidationError('corrected_amount must be greater than zero.')
        profile = getattr(log.container.item, 'chemical_profile', None)
        density = profile.density_g_per_ml if profile else None
        target_unit = corrected_unit or log.container.unit
        new_amt = convert_quantity(Decimal(corrected_amount), target_unit, log.container.unit, density_g_per_ml=density)

        # Reverse original deduction, then apply corrected deduction (full ledger audit)
        apply_container_delta(
            container_id=log.container_id,
            delta=log.amount_container_unit,
            entry_type=LedgerEntry.ENTRY_REVERSAL,
            actor=reviewer,
            source_reference=f'usage_log:{log.id}',
            note=f'Reversal prior to correction of usage log #{log.id}',
            allow_if_quarantined=True,
        )
        apply_container_delta(
            container_id=log.container_id,
            delta=-new_amt,
            entry_type=LedgerEntry.ENTRY_CORRECTION,
            actor=reviewer,
            source_reference=f'usage_log:{log.id}',
            note=note.strip() or f'Corrected usage log #{log.id} to {new_amt} {log.container.unit}',
            allow_if_quarantined=True,
        )
        log.corrected_amount_container_unit = new_amt
        log.status = UsageLog.STATUS_CORRECTED
        log.save(
            update_fields=[
                'corrected_amount_container_unit',
                'status',
                'reviewed_by',
                'reviewed_at',
                'review_note',
                'updated_at',
            ]
        )
        Notification.objects.create(
            recipient=log.user,
            category=Notification.CAT_USAGE_REVIEW,
            severity=Notification.SEV_INFO,
            title=f'Usage Log Corrected: {log.container.item.name}',
            message=f'Your log on {log.container.container_code} was corrected to {new_amt:g} {log.container.unit}.',
            link_path='/my-logs',
        )
        return log

    raise ValidationError(f'Invalid review decision "{decision}". Expected verify, correct, or reject.')


def _notify_chemists_for_controlled_checkout(checkout: ContainerCheckout):
    chemists = User.objects.filter(is_active=True, is_chemist=True)
    notifications = [
        Notification(
            recipient=chem,
            category=Notification.CAT_CONTROLLED,
            severity=Notification.SEV_WARNING,
            title=f'Controlled Bottle Removal Request: {checkout.container.item.name}',
            message=(
                f'{checkout.user.get_full_name() or checkout.user.username} wants to take '
                f'{checkout.container.container_code} ({checkout.get_removal_scope_display()}) to '
                f'{checkout.destination_room} ({checkout.keeping_spot}). Purpose: {checkout.purpose}'
            ),
            link_path='/controlled-confirmations',
        )
        for chem in chemists
    ]
    if notifications:
        Notification.objects.bulk_create(notifications)


def _notify_lab_staff_out_of_lab(checkout: ContainerCheckout):
    if checkout.removal_scope != ContainerCheckout.SCOPE_OUT_OF_LAB:
        return
    staff = User.objects.filter(
        is_active=True,
        lab_roles__lab_id=checkout.container.lab_id,
        lab_roles__role__in=[LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT],
    ).distinct()
    notifications = [
        Notification(
            recipient=member,
            category=Notification.CAT_USAGE_REVIEW,
            severity=Notification.SEV_INFO,
            title=f'Bottle Taken Out of Lab: {checkout.container.container_code}',
            message=(
                f'{checkout.user.get_full_name() or checkout.user.username} took '
                f'{checkout.container.item.name} to {checkout.destination_room} ({checkout.keeping_spot}). '
                f'Supervisor: {checkout.supervisor_name or "-"}.'
            ),
            link_path='/off-shelf',
        )
        for member in staff
    ]
    if notifications:
        Notification.objects.bulk_create(notifications)


@transaction.atomic
def submit_container_checkout(
    *,
    user,
    container_id: int,
    removal_scope: str,
    destination_room: str,
    keeping_spot: str,
    purpose: str,
    expected_return_at,
    destination_lab_id: int | None = None,
    supervisor_name: str = '',
    upfront_amount: Decimal | None = None,
    upfront_unit: str | None = None,
    client_uuid=None,
) -> tuple[ContainerCheckout, bool]:
    if client_uuid is not None:
        existing = ContainerCheckout.objects.select_related('container', 'container__item', 'container__lab').filter(
            client_uuid=client_uuid
        ).first()
        if existing:
            if existing.user_id != user.id:
                raise ValidationError('Duplicate client_uuid belongs to another user.')
            return existing, True

    dest_room = (destination_room or '').strip()
    spot = (keeping_spot or '').strip()
    purp = (purpose or '').strip()
    sup = (supervisor_name or '').strip()
    if not dest_room or not spot or not purp:
        raise ValidationError('destination_room, keeping_spot, and purpose are required.')
    if removal_scope == ContainerCheckout.SCOPE_OUT_OF_LAB and not sup:
        raise ValidationError('supervisor_name is required when taking a bottle out of its home lab.')
    if not expected_return_at:
        raise ValidationError('expected_return_at is required.')

    container = Container.objects.select_for_update().select_related(
        'item', 'item__chemical_profile', 'lab'
    ).get(pk=container_id)

    if container.status == Container.STATUS_UNASSIGNED or not container.item_id:
        raise ValidationError('This pre-printed QR container is not linked to a chemical yet.')
    if container.status == Container.STATUS_DISPOSED:
        raise ValidationError('Cannot remove a disposed container.')
    if container.status == Container.STATUS_QUARANTINED:
        raise ValidationError('Cannot remove a quarantined container.')
    if ContainerCheckout.objects.filter(container=container, status=ContainerCheckout.STATUS_CHECKED_OUT).exists():
        raise ValidationError(f'{container.container_code} is already checked out / off-shelf.')

    profile = getattr(container.item, 'chemical_profile', None)
    is_controlled = bool(profile and profile.is_controlled)

    upfront_log = None
    if upfront_amount is not None and Decimal(upfront_amount) > 0:
        upfront_log, _ = submit_usage_log(
            user=user,
            container_id=container.id,
            amount=Decimal(upfront_amount),
            unit=upfront_unit or container.unit,
            purpose=f'Removal upfront: {purp}',
        )

    now = timezone.now()
    initial_status = (
        ContainerCheckout.STATUS_PENDING_CHEMIST
        if is_controlled
        else ContainerCheckout.STATUS_CHECKED_OUT
    )
    kw = dict(
        container=container,
        user=user,
        removal_scope=removal_scope,
        destination_lab_id=destination_lab_id,
        destination_room=dest_room,
        keeping_spot=spot,
        supervisor_name=sup,
        purpose=purp,
        expected_return_at=expected_return_at,
        status=initial_status,
        is_controlled_snapshot=is_controlled,
        upfront_usage_log=upfront_log,
        checked_out_at=None if is_controlled else now,
    )
    if client_uuid is not None:
        kw['client_uuid'] = client_uuid

    checkout = ContainerCheckout.objects.create(**kw)
    if is_controlled:
        _notify_chemists_for_controlled_checkout(checkout)
    else:
        _notify_lab_staff_out_of_lab(checkout)
    return checkout, False


@transaction.atomic
def chemist_decide_container_checkout(*, checkout_id: int, chemist, approve: bool, note: str = '') -> ContainerCheckout:
    if not (chemist.is_chemist or chemist.effective_sys_admin):
        raise PermissionDenied('Only a Chemist or Sys Admin can confirm or reject controlled bottle removals.')
    checkout = ContainerCheckout.objects.select_for_update().select_related(
        'container', 'container__item', 'user', 'upfront_usage_log'
    ).get(pk=checkout_id)
    if checkout.status != ContainerCheckout.STATUS_PENDING_CHEMIST:
        raise ValidationError(f'Checkout is "{checkout.status}", not pending Chemist confirmation.')

    now = timezone.now()
    checkout.chemist_confirmed_by = chemist
    checkout.chemist_confirmed_at = now
    checkout.chemist_note = note.strip()

    if approve:
        if ContainerCheckout.objects.filter(
            container_id=checkout.container_id,
            status=ContainerCheckout.STATUS_CHECKED_OUT,
        ).exclude(pk=checkout.pk).exists():
            raise ValidationError(f'{checkout.container.container_code} is already checked out.')
        if checkout.upfront_usage_log and checkout.upfront_usage_log.status == UsageLog.STATUS_PENDING_CHEMIST:
            chemist_decide_controlled_log(
                log_id=checkout.upfront_usage_log_id,
                chemist=chemist,
                approve=True,
                note=note,
            )
        checkout.status = ContainerCheckout.STATUS_CHECKED_OUT
        checkout.checked_out_at = now
        notif_title = f'Controlled Removal Approved: {checkout.container.container_code}'
        notif_msg = f'Approved for {checkout.destination_room} ({checkout.keeping_spot}).'
        notif_sev = Notification.SEV_INFO
    else:
        if checkout.upfront_usage_log and checkout.upfront_usage_log.status == UsageLog.STATUS_PENDING_CHEMIST:
            chemist_decide_controlled_log(
                log_id=checkout.upfront_usage_log_id,
                chemist=chemist,
                approve=False,
                note=note,
            )
        checkout.status = ContainerCheckout.STATUS_REJECTED
        notif_title = f'Controlled Removal Rejected: {checkout.container.container_code}'
        notif_msg = f'Your removal request was rejected. {note}'.strip()
        notif_sev = Notification.SEV_WARNING

    checkout.save(
        update_fields=[
            'status',
            'checked_out_at',
            'chemist_confirmed_by',
            'chemist_confirmed_at',
            'chemist_note',
            'updated_at',
        ]
    )
    Notification.objects.create(
        recipient=checkout.user,
        category=Notification.CAT_CONTROLLED,
        severity=notif_sev,
        title=notif_title,
        message=notif_msg,
        link_path='/off-shelf',
    )
    return checkout


@transaction.atomic
def return_container_checkout(
    *,
    checkout_id: int,
    actor,
    consumed_amount: Decimal | None = None,
    consumed_unit: str | None = None,
    return_notes: str = '',
) -> ContainerCheckout:
    checkout = ContainerCheckout.objects.select_for_update().select_related(
        'container', 'container__item', 'user'
    ).get(pk=checkout_id)

    if checkout.user_id != actor.id and not actor.can_review_lab(checkout.container.lab_id):
        raise PermissionDenied('Only the borrower or lab staff can mark this bottle as returned.')
    if checkout.status != ContainerCheckout.STATUS_CHECKED_OUT:
        raise ValidationError(f'Only checked-out bottles can be returned (current status: {checkout.status}).')

    return_log = None
    if consumed_amount is not None and Decimal(consumed_amount) > 0:
        return_log, _ = submit_usage_log(
            user=checkout.user,
            container_id=checkout.container_id,
            amount=Decimal(consumed_amount),
            unit=consumed_unit or checkout.container.unit,
            purpose=f'Used while off-shelf: {checkout.purpose}',
            notes=return_notes or f'Returned from {checkout.destination_room} ({checkout.keeping_spot})',
        )

    checkout.return_usage_log = return_log
    checkout.status = ContainerCheckout.STATUS_RETURNED
    checkout.returned_at = timezone.now()
    checkout.returned_by = actor
    checkout.return_notes = (return_notes or '').strip()
    checkout.save(
        update_fields=[
            'return_usage_log',
            'status',
            'returned_at',
            'returned_by',
            'return_notes',
            'updated_at',
        ]
    )
    return checkout
