from decimal import Decimal
import datetime

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import LabRole
from equipment.models import EquipmentAsset
from inventory.models import (
    ChemicalProfile,
    Item,
    StorageCompatibilityRule,
    StorageGroup,
)
from inventory.services import receive_container
from labs.models import CabinetType, Lab, Location

User = get_user_model()


class Command(BaseCommand):
    help = 'Seed initial DMSE department labs, cabinet types, storage rules, and demo accounts.'

    def handle(self, *args, **options):
        lab1, _ = Lab.objects.get_or_create(
            code='DMSE-SYN',
            defaults={'name': 'Materials Synthesis Lab', 'building': 'Engineering Block B', 'room': 'B201'},
        )
        lab2, _ = Lab.objects.get_or_create(
            code='DMSE-POL',
            defaults={'name': 'Polymer Characterization Lab', 'building': 'Engineering Block B', 'room': 'B204'},
        )

        cab_flam, _ = CabinetType.objects.get_or_create(code='FLAM', defaults={'name': 'Flammables Cabinet'})
        cab_acid, _ = CabinetType.objects.get_or_create(code='ACID', defaults={'name': 'Corrosives / Acid Cabinet'})
        cab_gen, _ = CabinetType.objects.get_or_create(code='GEN', defaults={'name': 'General Shelf'})
        cab_ctrl, _ = CabinetType.objects.get_or_create(code='CTRL', defaults={'name': 'Locked Controlled Cabinet'})

        loc_syn_flam, _ = Location.objects.get_or_create(
            lab=lab1, code='SYN-F1', defaults={'cabinet_type': cab_flam, 'name': 'Flammables Cabinet 1'}
        )
        loc_syn_ctrl, _ = Location.objects.get_or_create(
            lab=lab1, code='SYN-C1', defaults={'cabinet_type': cab_ctrl, 'name': 'Controlled Safe 1'}
        )
        Location.objects.get_or_create(
            lab=lab2, code='POL-G1', defaults={'cabinet_type': cab_gen, 'name': 'General Reagent Shelf 1'}
        )

        sg_flam, _ = StorageGroup.objects.get_or_create(code='FLAM', defaults={'name': 'Flammables'})
        sg_acid, _ = StorageGroup.objects.get_or_create(code='ACID', defaults={'name': 'Strong Acids'})
        StorageCompatibilityRule.objects.get_or_create(
            storage_group=sg_flam,
            cabinet_type=cab_acid,
            defaults={'rule_mode': StorageCompatibilityRule.MODE_BLOCK, 'note': 'Never store flammables with acids.'},
        )
        StorageCompatibilityRule.objects.get_or_create(
            storage_group=sg_acid,
            cabinet_type=cab_flam,
            defaults={'rule_mode': StorageCompatibilityRule.MODE_BLOCK, 'note': 'Never store acids in flammables cabinet.'},
        )

        def ensure_user(username, email, password, **flags):
            user, created = User.objects.get_or_create(username=username, defaults={'email': email, **flags})
            if created:
                user.set_password(password)
                user.save()
            return user

        ensure_user('sysadmin', 'sysadmin@dmse.local', 'AdminPass123!', is_sys_admin=True, is_staff=True, is_superuser=True)
        chemist = ensure_user('chemist', 'chemist@dmse.local', 'ChemPass123!', is_chemist=True, first_name='Department', last_name='Chemist')
        ensure_user('academic', 'academic@dmse.local', 'AcadPass123!', is_academic_staff=True, first_name='Prof.', last_name='Perera')
        to_syn = ensure_user('to_syn', 'to.syn@dmse.local', 'OfficerPass123!', first_name='Nimal', last_name='Fernando')
        LabRole.objects.get_or_create(user=to_syn, lab=lab1, role=LabRole.ROLE_TECHNICAL_OFFICER)
        la_syn = ensure_user('la_syn', 'la.syn@dmse.local', 'AttendantPass123!', first_name='Kasun', last_name='Silva')
        LabRole.objects.get_or_create(user=la_syn, lab=lab1, role=LabRole.ROLE_LAB_ATTENDANT)
        ensure_user('student1', 'student1@dmse.local', 'StudentPass123!', is_student=True, student_or_staff_id='DMSE2026001', first_name='Amaya', last_name='Jayawardena')

        if not Item.objects.filter(name='Acetone (AR)').exists():
            acetone = Item.objects.create(name='Acetone (AR)', item_type='chemical', category='Solvent', default_unit='mL', reorder_level=Decimal('500'))
            ChemicalProfile.objects.create(
                item=acetone, cas_number='67-64-1', formula='C3H6O', density_g_per_ml=Decimal('0.7845'),
                hazard_level='medium', ghs_pictograms=['flammable', 'irritant'], signal_word='Warning',
                storage_group=sg_flam, safety_notes='Keep away from heat and sparks.',
            )
            receive_container(
                actor=chemist, item=acetone, lab=lab1, location=loc_syn_flam,
                initial_quantity=Decimal('2500'), unit='mL', lot_number='AC-2026-A',
                expiry_date=timezone.localdate() + datetime.timedelta(days=365),
            )

        if not Item.objects.filter(name='Potassium Cyanide').exists():
            kcn = Item.objects.create(name='Potassium Cyanide', item_type='chemical', category='Salt', default_unit='g', reorder_level=Decimal('50'))
            ChemicalProfile.objects.create(
                item=kcn, cas_number='151-50-8', formula='KCN', hazard_level='extreme',
                ghs_pictograms=['toxic', 'environmental_hazard'], signal_word='Danger',
                is_controlled=True, regulation_category='Schedule 1 Poison',
                safety_notes='Use strictly inside fume hood with Chemist approval.',
            )
            receive_container(
                actor=chemist, item=kcn, lab=lab1, location=loc_syn_ctrl,
                initial_quantity=Decimal('100'), unit='g', lot_number='KCN-2026-01',
                expiry_date=timezone.localdate() + datetime.timedelta(days=540),
            )

        if not Item.objects.filter(name='Analytical Balance 0.1mg').exists():
            bal = Item.objects.create(name='Analytical Balance 0.1mg', item_type='equipment', category='Instrument', default_unit='units')
            EquipmentAsset.objects.get_or_create(
                asset_tag='DMSE-EQ-001',
                defaults={'item': bal, 'serial_number': 'AB-90210', 'lab': lab1},
            )

        self.stdout.write(self.style.SUCCESS('Seeded DMSE Inventory demo environment successfully.'))
