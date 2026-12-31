<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="Chemical & Item Catalogue"
      subtitle="Department master catalogue with auto-generated SKUs, CAS numbers, GHS pictograms, and reorder thresholds."
      v-model:search="search"
      placeholder="Search chemical name, formula, CAS number, or SKU…"
      :has-active-filters="Boolean(search || typeFilter || controlledOnly)"
      @update:search="loadItems"
      @clear-filters="clearFilters"
    >
      <template v-slot:actions>
        <q-btn
          v-if="auth.canManageCatalogue && selected.length > 0"
          color="negative"
          icon="delete_sweep"
          :label="`Delete (${selected.length})`"
          @click="bulkDeleteOpen = true"
        />
        <q-btn v-if="auth.canManageCatalogue" class="dmse-gradient-btn" icon="add" label="Add Chemical / Item" @click="openCreate" />
      </template>

      <template v-slot:filters>
        <q-select
          v-model="typeFilter"
          :options="[
            { label: 'All Types', value: null },
            { label: 'Chemical', value: 'chemical' },
            { label: 'Glassware', value: 'glassware' },
            { label: 'Equipment', value: 'equipment' },
            { label: 'Consumable', value: 'consumable' }
          ]"
          emit-value map-options outlined dense
          class="dmse-flights-pill"
          style="min-width: 145px"
        />
        <q-btn
          rounded dense no-caps
          :unelevated="controlledOnly"
          :outline="!controlledOnly"
          :color="controlledOnly ? 'deep-orange' : 'grey-7'"
          icon="gpp_maybe"
          label="Controlled only"
          class="q-px-md"
          @click="controlledOnly = !controlledOnly"
        />
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="sortBy" v-model:descending="descending" />
        <q-space />
        <div class="text-caption text-weight-medium" style="color: var(--muted)">{{ sortedItems.length }} item(s)</div>
      </template>
    </FlightsFilterConsole>

    <div v-if="loading" class="dmse-flights-list q-pa-md">
      <q-skeleton v-for="n in 6" :key="n" type="rect" height="54px" class="q-mb-sm" />
    </div>

    <div v-else-if="!sortedItems.length" class="dmse-card q-pa-xl text-center">
      <q-icon name="menu_book" size="48px" color="grey-5" />
      <div class="text-h6 q-mt-sm">No catalogue items match</div>
    </div>

    <div v-else class="dmse-flights-list">
      <div v-for="row in pagedItems" :key="row.id" class="dmse-flights-row">
        <div class="dmse-flights-row-head" @click="toggleExpand(row.id)">
          <div @click.stop v-if="auth.canManageCatalogue">
            <q-checkbox
              :model-value="selected.some((r) => r.id === row.id)"
              @update:model-value="(val) => toggleSelect(row, val)"
              dense
            />
          </div>
          <div v-else />

          <div class="col" style="min-width: 0">
            <div class="row items-center q-gutter-xs">
              <span class="text-weight-bolder" style="color: var(--brand); font-size: 15px">{{ row.name }}</span>
              <q-badge v-if="row.chemical_profile?.is_controlled" color="deep-orange">CONTROLLED</q-badge>
            </div>
            <div class="text-caption" style="color: var(--muted)">
              SKU: <code>{{ row.sku }}</code>
              <span v-if="row.chemical_profile?.cas_number"> · CAS {{ row.chemical_profile.cas_number }}</span>
              <span v-if="row.chemical_profile?.formula"> · {{ row.chemical_profile.formula }}</span>
            </div>
          </div>

          <div class="dmse-flights-hide-sm">
            <q-chip
              v-for="g in row.chemical_profile?.ghs_pictograms || []"
              :key="g"
              dense size="sm" color="amber-9" text-color="white"
            >
              {{ g }}
            </q-chip>
          </div>

          <div class="text-right">
            <q-badge color="grey-3" text-color="dark" class="q-px-sm">{{ row.item_type }}</q-badge>
            <div class="text-caption" style="color: var(--muted)">
              Min: {{ Number(row.reorder_level || 0) }} {{ row.default_unit }}
            </div>
          </div>

          <div class="dmse-flights-hide-sm">
            <q-badge :color="row.is_active ? 'positive' : 'grey'">{{ row.is_active ? 'Active' : 'Inactive' }}</q-badge>
          </div>

          <q-btn flat round dense :icon="expandedIds.has(row.id) ? 'expand_less' : 'expand_more'" color="grey-7" />
        </div>

        <q-slide-transition>
          <div v-if="expandedIds.has(row.id)" class="dmse-flights-row-detail">
            <div class="row q-col-gutter-md q-mb-sm">
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Category</div>
                <div class="text-body2">{{ row.category || '—' }}</div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Storage Group</div>
                <div class="text-body2">{{ row.chemical_profile?.storage_group_name || '—' }}</div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Hazard Level</div>
                <div class="text-body2 text-capitalize">{{ row.chemical_profile?.hazard_level || '—' }}</div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Density (g/mL)</div>
                <div class="text-body2">{{ row.chemical_profile?.density_g_per_ml || '—' }}</div>
              </div>
            </div>
            <div class="row q-gutter-sm items-center">
              <q-btn
                v-if="row.chemical_profile?.sds_url"
                size="sm" outline color="primary" icon="description" label="View SDS"
                :href="row.chemical_profile.sds_url" target="_blank"
              />
              <q-btn
                size="sm" outline color="secondary" icon="science" label="Find Bottles"
                :to="`/inventory?search=${encodeURIComponent(row.name)}`"
              />
              <q-space />
              <template v-if="auth.canManageCatalogue">
                <q-btn size="sm" outline color="primary" icon="edit" label="Edit" @click="openEdit(row)" />
                <q-btn size="sm" flat color="negative" icon="delete_outline" label="Delete" @click="deleteItem(row)" />
              </template>
            </div>
          </div>
        </q-slide-transition>
      </div>
    </div>

    <div v-if="sortedItems.length > pageSize" class="row justify-center q-mt-md">
      <q-pagination v-model="currentPage" :max="totalPages" :max-pages="7" color="accent" active-color="primary" boundary-numbers direction-links />
    </div>

    <q-dialog v-model="dialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 500px">
        <q-card-section class="text-h6 text-weight-bold">{{ editingId ? 'Edit Catalogue Item' : 'Create Catalogue Item' }}</q-card-section>
        <q-card-section class="scroll" style="max-height: 74vh">
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <q-input v-model="form.name" outlined dense label="Name *" />
              <div class="row q-col-gutter-sm">
                <q-select v-model="form.item_type" :options="['chemical', 'glassware', 'equipment', 'consumable']" outlined dense label="Type *" class="col-6" />
                <q-input v-model="form.default_unit" outlined dense label="Default Unit *" class="col-6" />
              </div>
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">SKU</div>
            <q-input
              v-if="auth.isSysAdmin"
              v-model="form.sku"
              outlined dense
              :label="editingId ? 'SKU (SysAdmin override — preserved if blank)' : 'SKU (SysAdmin override — auto-generated if blank)'"
            />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ editingId ? `Current SKU: ${form.sku} (manual override restricted to SysAdmin)` : 'SKU auto-assigned by system' }}
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <div class="row q-col-gutter-sm">
                <q-input v-model="form.category" outlined dense label="Category" class="col-6" />
                <q-input v-model="form.reorder_level" type="number" outlined dense label="Reorder Threshold" class="col-6" />
              </div>
              <template v-if="form.item_type === 'chemical'">
                <div class="row q-col-gutter-sm">
                  <q-input v-model="form.cas_number" outlined dense label="CAS Number" class="col-6" />
                  <q-input v-model="form.formula" outlined dense label="Formula" class="col-6" />
                </div>
                <div class="row q-col-gutter-sm">
                  <q-select v-model="form.hazard_level" :options="['low', 'medium', 'high', 'extreme']" outlined dense label="Hazard Level" class="col-6" />
                  <q-input v-model="form.density_g_per_ml" type="number" step="any" outlined dense label="Density (g/mL)" class="col-6" />
                </div>
                <InlineCreateSelect
                  v-model="form.storage_group"
                  entity="storage_group"
                  :options="storageGroups"
                  option-value="id"
                  option-label="name"
                  label="Storage Group"
                  clearable
                  @created="(sg) => storageGroups.push(sg)"
                />
                <q-input v-model="form.ghs_text" outlined dense label="GHS Pictograms (comma-separated)" />
                <q-checkbox v-model="form.is_controlled" label="Controlled Substance (requires Chemist confirmation)" />
                <q-input v-model="form.sds_url" outlined dense label="SDS URL" />
              </template>
              <q-toggle v-model="form.is_active" label="Active" color="positive" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="editingId ? 'Save Changes' : 'Create'" @click="saveItem" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <BulkDeleteDialog
      v-model="bulkDeleteOpen"
      entity="items"
      entity-label="catalogue item(s)"
      :items="selected"
      @deleted="onBulkDeleted"
    />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import FlightsFilterConsole from '../components/FlightsFilterConsole.vue'
import InlineCreateSelect from '../components/InlineCreateSelect.vue'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const route = useRoute()
const auth = useAuthStore()
const $q = useQuasar()

const items = ref([])
const selected = ref([])
const expandedIds = ref(new Set())
const bulkDeleteOpen = ref(false)
const storageGroups = ref([])
const loading = ref(false)
const search = ref(String(route.query.search || ''))
const typeFilter = ref(null)
const controlledOnly = ref(false)
const sortBy = ref('name')
const descending = ref(false)
const currentPage = ref(1)
const pageSize = 25

const dialog = ref(false)
const editingId = ref(null)
const form = ref({
  sku: '', name: '', item_type: 'chemical', category: 'Other', default_unit: 'mL', reorder_level: 0,
  is_active: true, cas_number: '', formula: '', hazard_level: 'low', density_g_per_ml: '',
  storage_group: null, ghs_text: '', is_controlled: false, sds_url: ''
})

const sortOptions = [
  { label: 'Name', value: 'name' },
  { label: 'SKU', value: 'sku' },
  { label: 'Type', value: 'item_type' },
  { label: 'CAS', value: 'cas' },
  { label: 'Reorder Level', value: 'reorder_num' }
]

watch(() => route.query.search, (val) => {
  if (val !== undefined) {
    search.value = String(val || '')
    loadItems()
  }
})

const sortedItems = computed(() => {
  let list = items.value.filter((it) => {
    if (typeFilter.value && it.item_type !== typeFilter.value) return false
    if (controlledOnly.value && !it.chemical_profile?.is_controlled) return false
    return true
  })
  const dir = descending.value ? -1 : 1
  const key = sortBy.value
  list = [...list].sort((a, b) => {
    if (key === 'reorder_num') return (Number(a.reorder_level || 0) - Number(b.reorder_level || 0)) * dir
    if (key === 'cas') return String(a.chemical_profile?.cas_number || '').localeCompare(String(b.chemical_profile?.cas_number || '')) * dir
    return String(a[key] || '').toLowerCase().localeCompare(String(b[key] || '').toLowerCase()) * dir
  })
  return list
})

const totalPages = computed(() => Math.max(1, Math.ceil(sortedItems.value.length / pageSize)))
const pagedItems = computed(() => {
  const start = (currentPage.value - 1) * pageSize
  return sortedItems.value.slice(start, start + pageSize)
})

function toggleExpand(id) {
  const next = new Set(expandedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedIds.value = next
}

function toggleSelect(row, checked) {
  if (checked && !selected.value.some((r) => r.id === row.id)) selected.value = [...selected.value, row]
  else if (!checked) selected.value = selected.value.filter((r) => r.id !== row.id)
}

function clearFilters() {
  search.value = ''
  typeFilter.value = null
  controlledOnly.value = false
  loadItems()
}

async function loadItems() {
  loading.value = true
  currentPage.value = 1
  try {
    items.value = await fetchAllPages('/items/', { search: search.value || undefined })
  } finally {
    loading.value = false
  }
}

function onBulkDeleted() {
  selected.value = []
  loadItems()
}

function openCreate() {
  editingId.value = null
  form.value = {
    sku: '', name: '', item_type: 'chemical', category: 'Other', default_unit: 'mL', reorder_level: 0,
    is_active: true, cas_number: '', formula: '', hazard_level: 'low', density_g_per_ml: '',
    storage_group: null, ghs_text: '', is_controlled: false, sds_url: ''
  }
  dialog.value = true
}

function openEdit(row) {
  editingId.value = row.id
  const p = row.chemical_profile || {}
  form.value = {
    sku: row.sku || '',
    name: row.name,
    item_type: row.item_type,
    category: row.category || 'Other',
    default_unit: row.default_unit,
    reorder_level: row.reorder_level || 0,
    is_active: Boolean(row.is_active),
    cas_number: p.cas_number || '',
    formula: p.formula || '',
    hazard_level: p.hazard_level || 'low',
    density_g_per_ml: p.density_g_per_ml || '',
    storage_group: p.storage_group || null,
    ghs_text: (p.ghs_pictograms || []).join(', '),
    is_controlled: Boolean(p.is_controlled),
    sds_url: p.sds_url || ''
  }
  dialog.value = true
}

async function saveItem() {
  try {
    const payload = {
      name: form.value.name,
      item_type: form.value.item_type,
      category: form.value.category,
      default_unit: form.value.default_unit,
      reorder_level: form.value.reorder_level || 0,
      is_active: form.value.is_active
    }
    if (auth.isSysAdmin) payload.sku = form.value.sku
    if (form.value.item_type === 'chemical') {
      payload.chemical_profile = {
        cas_number: form.value.cas_number,
        formula: form.value.formula,
        hazard_level: form.value.hazard_level,
        density_g_per_ml: form.value.density_g_per_ml || null,
        storage_group: form.value.storage_group,
        ghs_pictograms: form.value.ghs_text.split(',').map((s) => s.trim()).filter(Boolean),
        is_controlled: form.value.is_controlled,
        sds_url: form.value.sds_url
      }
    }
    if (editingId.value) {
      await api.patch(`/items/${editingId.value}/`, payload)
      $q.notify({ type: 'positive', message: 'Catalogue item updated.' })
    } else {
      await api.post('/items/', payload)
      $q.notify({ type: 'positive', message: 'Catalogue item created.' })
    }
    dialog.value = false
    loadItems()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function deleteItem(row) {
  $q.dialog({
    title: `Delete ${row.name} (${row.sku})?`,
    message: 'Items linked to existing containers or equipment cannot be deleted.',
    cancel: true,
    ok: { label: 'Delete', color: 'negative' }
  }).onOk(async () => {
    try {
      await api.delete(`/items/${row.id}/`)
      $q.notify({ type: 'info', message: `Deleted ${row.name}.` })
      loadItems()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(async () => {
  loadItems()
  storageGroups.value = await fetchAllPages('/storage-groups/')
})
</script>
