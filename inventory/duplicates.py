"""SysAdmin-only duplicate detection & atomic merging preserving SKU, container_code, and QR."""
from collections import defaultdict
from decimal import Decimal
from difflib import SequenceMatcher
import re

from django.core.exceptions import ValidationError
from django.db import transaction

from compliance.models import StockTakeLine
from equipment.models import EquipmentAsset
from labs.models import Location
from usage.models import ContainerCheckout, UsageLog
from .models import ChemicalProfile, Container, Item, LedgerEntry, Supplier
from .services import apply_container_delta, convert_quantity


def _norm(val: str | None) -> str:
    return ' '.join((val or '').strip().lower().split())


def _item_dict(item: Item) -> dict:
    prof = getattr(item, 'chemical_profile', None)
    return {
        'id': item.id,
        'sku': item.sku,
        'name': item.name,
        'item_type': item.item_type,
        'cas_number': prof.cas_number if prof else '',
        'formula': prof.formula if prof else '',
        'container_count': item.containers.count(),
        'equipment_count': item.equipment_assets.count(),
    }


def _container_dict(c: Container) -> dict:
    return {
        'id': c.id,
        'container_code': c.container_code,
        'qr_token': c.qr_token,
        'custom_qr_url': c.custom_qr_url,
        'item_name': c.item.name if c.item_id else 'Unassigned QR',
        'item_sku': c.item.sku if c.item_id else '',
        'lab_code': c.lab.code if c.lab_id else '',
        'location_code': c.location.code if c.location else '',
        'lot_number': c.lot_number,
        'manufacturer_sku': c.manufacturer_sku,
        'current_quantity': str(c.current_quantity),
        'unit': c.unit,
        'status': c.status,
        'usage_count': c.usage_logs.count(),
        'ledger_count': c.ledger_entries.count(),
    }


_CHEM_SYNONYMS = {
    'isopropyl alcohol': '2 propanol',
    'isopropanol': '2 propanol',
    'ethyl alcohol': 'ethanol',
    'methyl alcohol': 'methanol',
    'methyl ethyl ketone': 'butanone',
    'mek': 'butanone',
    '2 butanone': 'butanone',
    'glycerine': 'glycerol',
    'thiocarbamide': 'thiourea',
    'cupric sulfate': 'copper 2 sulfate',
    'ferric chloride': 'iron 3 chloride',
    'stannous chloride': 'tin 2 chloride',
    'ethanal': 'acetaldehyde',
    'ethanediol': 'ethylene glycol',
    'dmso': 'dimethyl sulfoxide',
    'dmf': 'dimethyl formamide',
    'dmac': 'dimethyl acetamide',
    'dcm': 'dichloromethane',
    'methylene chloride': 'dichloromethane',
    'orthophosphoric acid': 'phosphoric acid',
}


def canonicalize_chemical_name(val: str | None) -> str:
    s = _norm(val)
    if not s:
        return ''
    s = s.replace('sulph', 'sulf').replace('pottas', 'potass').replace('pottac', 'potass')
    s = s.replace('(iv)', ' 4 ').replace('(iii)', ' 3 ').replace('(ii)', ' 2 ').replace('(i)', ' 1 ')
    s = re.sub(r'\b(iv)\b', '4', s)
    s = re.sub(r'\b(iii)\b', '3', s)
    s = re.sub(r'\b(ii)\b', '2', s)
    s = re.sub(
        r'\b(ar|gr|lr|acs|anhydrous|monohydrate|dihydrate|pentahydrate|hexahydrate|dodecahydrate|'
        r'hydrated|purified|extra|pure|analytical|laboratory|grade|commercial|technical|glacial|'
        r'reagent|solution|pellets|rolls|dry|tribasic)\b',
        ' ',
        s,
    )
    s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
    return _CHEM_SYNONYMS.get(s, s)


def find_potential_chemical_duplicates(name: str, cas_number: str = '', *, exclude_item_id: int | None = None, threshold: float = 0.84) -> list[dict]:
    """Return exact, CAS, synonym/base-variant, or fuzzy near-match existing catalogue items (non-blocking)."""
    raw_norm = _norm(name)
    canon = canonicalize_chemical_name(name)
    cas_norm = _norm(cas_number)
    if not raw_norm and not cas_norm:
        return []

    qs = Item.objects.select_related('chemical_profile').all()
    if exclude_item_id:
        qs = qs.exclude(pk=exclude_item_id)

    matches = []
    for it in qs:
        prof = getattr(it, 'chemical_profile', None)
        it_cas = _norm(prof.cas_number if prof else '')
        it_norm = _norm(it.name)
        it_canon = canonicalize_chemical_name(it.name)

        if cas_norm and it_cas and cas_norm == it_cas:
            matches.append({'id': it.id, 'sku': it.sku, 'name': it.name, 'match_type': 'Same CAS', 'similarity': 1.0})
        elif raw_norm and raw_norm == it_norm:
            matches.append({'id': it.id, 'sku': it.sku, 'name': it.name, 'match_type': 'Exact Name', 'similarity': 1.0})
        elif canon and it_canon and canon == it_canon:
            matches.append({'id': it.id, 'sku': it.sku, 'name': it.name, 'match_type': 'Base / Synonym Variant', 'similarity': 0.96})
        elif canon and it_canon and len(canon) >= 4 and len(it_canon) >= 4:
            sim = SequenceMatcher(None, canon, it_canon).ratio()
            if sim >= threshold:
                matches.append({'id': it.id, 'sku': it.sku, 'name': it.name, 'match_type': 'Fuzzy Near-Match', 'similarity': round(sim, 3)})
    return sorted(matches, key=lambda m: -m['similarity'])[:5]


def _location_dict(loc: Location) -> dict:
    return {
        'id': loc.id,
        'lab_code': loc.lab.code,
        'code': loc.code,
        'name': loc.name,
        'cabinet': loc.cabinet,
        'row': loc.row,
        'column': loc.column,
        'cabinet_type_name': loc.cabinet_type.name,
        'container_count': loc.containers.count(),
    }


def _supplier_dict(sup: Supplier) -> dict:
    return {
        'id': sup.id,
        'code': sup.code,
        'name': sup.name,
        'email': sup.email,
        'phone': sup.phone,
        'container_count': sup.containers.count(),
    }


def _cluster_from_groups(groups: dict, reason_label: str, serializer_fn) -> list[dict]:
    clusters = []
    seen_sets = set()
    for key, objs in groups.items():
        if len(objs) < 2:
            continue
        sig = tuple(sorted(o.id for o in objs))
        if sig in seen_sets:
            continue
        seen_sets.add(sig)
        objs_sorted = sorted(objs, key=lambda o: o.id)
        clusters.append({
            'key': f'{reason_label}:{key}',
            'reason': f'{reason_label}: {key}',
            'records': [serializer_fn(o) for o in objs_sorted],
        })
    return clusters


def detect_duplicates(entity_type: str = 'all') -> dict:
    result = {}

    if entity_type in ('all', 'items'):
        items = list(Item.objects.select_related('chemical_profile').prefetch_related('containers', 'equipment_assets'))
        by_name = defaultdict(list)
        by_cas = defaultdict(list)
        for it in items:
            nn = _norm(it.name)
            if nn:
                by_name[nn].append(it)
            prof = getattr(it, 'chemical_profile', None)
            if prof and _norm(prof.cas_number):
                by_cas[_norm(prof.cas_number)].append(it)
        clusters = _cluster_from_groups(by_name, 'Same Name', _item_dict)
        for cl in clusters:
            cl['match_type'] = 'exact'
            cl['similarity'] = 1.0
        existing_sigs = {tuple(sorted(r['id'] for r in c['records'])) for c in clusters}
        for cl in _cluster_from_groups(by_cas, 'Same CAS', _item_dict):
            sig = tuple(sorted(r['id'] for r in cl['records']))
            if sig not in existing_sigs:
                cl['match_type'] = 'cas'
                cl['similarity'] = 1.0
                clusters.append(cl)
                existing_sigs.add(sig)

        # Base chemical / synonym / grade-variant clusters
        by_canon = defaultdict(list)
        for it in items:
            cn = canonicalize_chemical_name(it.name)
            if cn:
                by_canon[cn].append(it)
        for cl in _cluster_from_groups(by_canon, 'Base / Synonym Variant', _item_dict):
            sig = tuple(sorted(r['id'] for r in cl['records']))
            if sig not in existing_sigs:
                cl['match_type'] = 'variant'
                cl['similarity'] = 0.96
                clusters.append(cl)
                existing_sigs.add(sig)

        # Fuzzy near-match pairs (SequenceMatcher >= 0.84)
        for i in range(len(items)):
            ci = canonicalize_chemical_name(items[i].name)
            if len(ci) < 4:
                continue
            for j in range(i + 1, len(items)):
                cj = canonicalize_chemical_name(items[j].name)
                if len(cj) < 4 or ci == cj:
                    continue
                sim = SequenceMatcher(None, ci, cj).ratio()
                if sim >= 0.84:
                    pair = sorted([items[i], items[j]], key=lambda o: o.id)
                    sig = tuple(o.id for o in pair)
                    if sig not in existing_sigs:
                        existing_sigs.add(sig)
                        clusters.append({
                            'key': f'fuzzy:{sig[0]}-{sig[1]}',
                            'reason': f'Fuzzy Near-Match ({int(round(sim * 100))}%): {pair[0].name} ≈ {pair[1].name}',
                            'match_type': 'fuzzy',
                            'similarity': round(sim, 3),
                            'records': [_item_dict(o) for o in pair],
                        })

        result['items'] = clusters

    if entity_type in ('all', 'containers'):
        containers = list(
            Container.objects.exclude(status__in=[Container.STATUS_DISPOSED, Container.STATUS_UNASSIGNED])
            .select_related('item', 'lab', 'location')
            .prefetch_related('usage_logs', 'ledger_entries')
        )
        by_key = defaultdict(list)
        for c in containers:
            key = f'{c.item_id}|{c.lab_id}|{_norm(c.lot_number)}|{c.location_id or 0}'
            by_key[key].append(c)
        clusters = []
        for key, objs in by_key.items():
            if len(objs) < 2:
                continue
            objs_sorted = sorted(objs, key=lambda o: o.id)
            sample = objs_sorted[0]
            clusters.append({
                'key': f'container:{key}',
                'reason': f'{sample.item.name} · {sample.lab.code} · Lot "{sample.lot_number or "none"}" · Loc "{sample.location.code if sample.location else "unassigned"}"',
                'records': [_container_dict(o) for o in objs_sorted],
            })
        result['containers'] = clusters

    if entity_type in ('all', 'locations'):
        locs = list(Location.objects.select_related('lab', 'cabinet_type').prefetch_related('containers'))
        by_name = defaultdict(list)
        by_spot = defaultdict(list)
        for loc in locs:
            nn = _norm(loc.name)
            if nn:
                by_name[f'{loc.lab.code} / {nn}'].append(loc)
            spot_parts = [_norm(loc.cabinet), _norm(loc.row), _norm(loc.column)]
            if any(spot_parts):
                by_spot[f'{loc.lab.code} / {"-".join(spot_parts)}'].append(loc)
        clusters = _cluster_from_groups(by_name, 'Same Lab & Name', _location_dict)
        existing_sigs = {tuple(sorted(r['id'] for r in c['records'])) for c in clusters}
        for cl in _cluster_from_groups(by_spot, 'Same Physical Spot', _location_dict):
            sig = tuple(sorted(r['id'] for r in cl['records']))
            if sig not in existing_sigs:
                clusters.append(cl)
        result['locations'] = clusters

    if entity_type in ('all', 'suppliers'):
        sups = list(Supplier.objects.prefetch_related('containers'))
        by_name = defaultdict(list)
        by_email = defaultdict(list)
        for s in sups:
            if _norm(s.name):
                by_name[_norm(s.name)].append(s)
            if _norm(s.email):
                by_email[_norm(s.email)].append(s)
        clusters = _cluster_from_groups(by_name, 'Same Name', _supplier_dict)
        existing_sigs = {tuple(sorted(r['id'] for r in c['records'])) for c in clusters}
        for cl in _cluster_from_groups(by_email, 'Same Email', _supplier_dict):
            sig = tuple(sorted(r['id'] for r in cl['records']))
            if sig not in existing_sigs:
                clusters.append(cl)
        result['suppliers'] = clusters

    return result


@transaction.atomic
def merge_duplicates(
    *,
    entity_type: str,
    primary_id: int,
    duplicate_ids: list[int],
    actor,
    sum_quantities: bool = True,
) -> dict:
    dup_ids = sorted({int(x) for x in duplicate_ids if int(x) != int(primary_id)})
    if not dup_ids:
        raise ValidationError('Provide at least one duplicate record distinct from primary_id.')

    if entity_type == 'items':
        primary = Item.objects.select_for_update().get(pk=primary_id)
        dups = list(Item.objects.select_for_update().filter(pk__in=dup_ids))
        if len(dups) != len(dup_ids):
            raise ValidationError('One or more duplicate item IDs do not exist.')

        preserved_sku = primary.sku
        p_prof = getattr(primary, 'chemical_profile', None)
        merged_count = 0
        for dup in dups:
            # Backfill blank fields on primary without overwriting SKU or populated metadata
            if not primary.description and dup.description:
                primary.description = dup.description
            if primary.category in ('', 'Other') and dup.category and dup.category != 'Other':
                primary.category = dup.category
            d_prof = getattr(dup, 'chemical_profile', None)
            if d_prof:
                if not p_prof:
                    p_prof = ChemicalProfile.objects.create(item=primary)
                for field in ('cas_number', 'formula', 'h_statements', 'p_statements', 'safety_notes', 'regulation_category', 'sds_url'):
                    if not getattr(p_prof, field) and getattr(d_prof, field):
                        setattr(p_prof, field, getattr(d_prof, field))
                if not p_prof.density_g_per_ml and d_prof.density_g_per_ml:
                    p_prof.density_g_per_ml = d_prof.density_g_per_ml
                if not p_prof.storage_group_id and d_prof.storage_group_id:
                    p_prof.storage_group_id = d_prof.storage_group_id
                if not p_prof.sds_file and d_prof.sds_file:
                    p_prof.sds_file = d_prof.sds_file
                if d_prof.is_controlled:
                    p_prof.is_controlled = True
                p_prof.save()

            # Re-point containers & equipment while preserving EVERY bottle's container_code & QR
            Container.objects.filter(item=dup).update(item=primary)
            EquipmentAsset.objects.filter(item=dup).update(item=primary)
            dup.delete()
            merged_count += 1

        primary.sku = preserved_sku
        primary.save()
        return {'entity_type': 'items', 'primary_id': primary.id, 'preserved_sku': primary.sku, 'merged_count': merged_count}

    if entity_type == 'containers':
        primary = Container.objects.select_for_update().select_related('item', 'item__chemical_profile').get(pk=primary_id)
        dups = list(Container.objects.select_for_update().filter(pk__in=dup_ids))
        if len(dups) != len(dup_ids):
            raise ValidationError('One or more duplicate container IDs do not exist.')

        preserved_code = primary.container_code
        preserved_qr = primary.qr_token
        preserved_custom_qr = primary.custom_qr_url
        density = getattr(getattr(primary.item, 'chemical_profile', None), 'density_g_per_ml', None)
        merged_codes = []

        for dup in dups:
            if not primary.lot_number and dup.lot_number:
                primary.lot_number = dup.lot_number
            if not primary.manufacturer_sku and dup.manufacturer_sku:
                primary.manufacturer_sku = dup.manufacturer_sku
            if not primary.expiry_date and dup.expiry_date:
                primary.expiry_date = dup.expiry_date
            if not primary.supplier_id and dup.supplier_id:
                primary.supplier_id = dup.supplier_id
            if not primary.notes and dup.notes:
                primary.notes = dup.notes
            if not preserved_custom_qr and dup.custom_qr_url:
                preserved_custom_qr = dup.custom_qr_url

            # Re-point usage logs, off-shelf checkouts, and stock-take lines
            UsageLog.objects.filter(container=dup).update(container=primary)
            ContainerCheckout.objects.filter(container=dup).update(container=primary)
            for line in list(StockTakeLine.objects.filter(container=dup)):
                if StockTakeLine.objects.filter(stock_take=line.stock_take, container=primary).exists():
                    line.delete()
                else:
                    line.container = primary
                    line.save(update_fields=['container'])

            # Combine stock via append-only LedgerEntry
            if sum_quantities and dup.current_quantity > Decimal('0'):
                add_qty = convert_quantity(dup.current_quantity, dup.unit, primary.unit, density_g_per_ml=density)
                apply_container_delta(
                    container_id=primary.id,
                    delta=add_qty,
                    entry_type=LedgerEntry.ENTRY_ADJUST,
                    actor=actor,
                    source_reference=f'merge:{dup.container_code}',
                    note=f'Merged {dup.current_quantity} {dup.unit} from duplicate {dup.container_code}',
                    allow_if_quarantined=True,
                )
                primary.refresh_from_db()

            merged_codes.append(dup.container_code)
            if dup.ledger_entries.exists():
                before = dup.current_quantity
                dup.current_quantity = Decimal('0')
                dup.status = Container.STATUS_DISPOSED
                dup.notes = f'{dup.notes}\n[MERGED INTO {preserved_code}]'.strip()
                dup.save(update_fields=['current_quantity', 'status', 'notes', 'updated_at'])
                LedgerEntry.objects.create(
                    container=dup,
                    entry_type=LedgerEntry.ENTRY_DISPOSE,
                    delta_quantity=-before,
                    before_quantity=before,
                    after_quantity=Decimal('0'),
                    unit=dup.unit,
                    actor=actor,
                    source_reference=f'merged_into:{preserved_code}',
                    note=f'Retired duplicate merged into {preserved_code}',
                )
            else:
                dup.delete()

        primary.container_code = preserved_code
        primary.qr_token = preserved_qr
        primary.custom_qr_url = preserved_custom_qr
        primary.save()
        return {
            'entity_type': 'containers',
            'primary_id': primary.id,
            'preserved_container_code': preserved_code,
            'preserved_qr_token': preserved_qr,
            'merged_codes': merged_codes,
            'merged_count': len(merged_codes),
        }

    if entity_type == 'locations':
        primary = Location.objects.select_for_update().get(pk=primary_id)
        dups = list(Location.objects.select_for_update().filter(pk__in=dup_ids))
        if len(dups) != len(dup_ids):
            raise ValidationError('One or more duplicate location IDs do not exist.')
        for dup in dups:
            Container.objects.filter(location=dup).update(location=primary, lab=primary.lab)
            EquipmentAsset.objects.filter(location=dup).update(location=primary, lab=primary.lab)
            if not primary.cabinet and dup.cabinet:
                primary.cabinet = dup.cabinet
            if not primary.row and dup.row:
                primary.row = dup.row
            if not primary.column and dup.column:
                primary.column = dup.column
            dup.delete()
        primary.save()
        return {'entity_type': 'locations', 'primary_id': primary.id, 'merged_count': len(dups)}

    if entity_type == 'suppliers':
        primary = Supplier.objects.select_for_update().get(pk=primary_id)
        dups = list(Supplier.objects.select_for_update().filter(pk__in=dup_ids))
        if len(dups) != len(dup_ids):
            raise ValidationError('One or more duplicate supplier IDs do not exist.')
        for dup in dups:
            Container.objects.filter(supplier=dup).update(supplier=primary)
            for field in ('contact_name', 'email', 'phone', 'catalog_url', 'notes'):
                if not getattr(primary, field) and getattr(dup, field):
                    setattr(primary, field, getattr(dup, field))
            dup.delete()
        primary.save()
        return {'entity_type': 'suppliers', 'primary_id': primary.id, 'merged_count': len(dups)}

    raise ValidationError(f'Unsupported duplicate entity_type "{entity_type}".')
