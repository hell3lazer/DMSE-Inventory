<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">Chemical & Item Catalogue</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Department master catalogue with optional auto-generated SKUs, CAS numbers, GHS pictograms, and reorder thresholds.
        </div>
      </div>
      <div class="row q-gutter-sm items-center">
        <q-input v-model="search" dense outlined clearable placeholder="Search name, CAS, SKU..." debounce="300" @update:model-value="loadItems" />
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="pagination.sortBy" v-model:descending="pagination.descending" />
        <q-btn
          v-if="auth.canManageCatalogue && selected.length > 0"
          color="negative"
          icon="delete_sweep"
          :label="`Delete Selected (${selected.length})`"
          @click="bulkDeleteOpen = true"
        />
        <q-btn v-if="auth.canManageCatalogue" class="dmse-gradient-btn" icon="add" label="Add Chemical / Item" @click="openCreate" />
      </div>
    </div>

    <q-table
      :rows="items"
      :columns="columns"
      row-key="id"
      :loading="loading"
      :selection="auth.canManageCatalogue ? 'multiple' : 'none'"
      v-model:selected="selected"
      v-model:pagination="pagination"
      :grid="$q.screen.lt.md"
      flat
      class="dmse-table"
    >
      <template v-slot:body-cell-controlled="props">
        <q-td :props="props">
          <q-badge v-if="props.row.chemical_profile?.is_controlled" color="deep-orange">CONTROLLED</q-badge>
          <span v-else class="text-grey-6">No</span>
        </q-td>
      </template>
      <template v-slot:body-cell-ghs="props">
        <q-td :props="props">
          <q-chip
            v-for="g in props.row.chemical_profile?.ghs_pictograms || []"
            :key="g"
            dense
            size="sm"
            color="amber-9"
            text-color="white"
          >
            {{ g }}
          </q-chip>
        </q-td>
      </template>
      <template v-slot:body-cell-actions="props">
        <q-td :props="props" class="q-gutter-xs" v-if="auth.canManageCatalogue">
          <q-btn flat round dense size="sm" color="primary" icon="edit" title="Edit Item" @click="openEdit(props.row)" />
          <q-btn flat round dense size="sm" color="negative" icon="delete_outline" title="Delete Item" @click="deleteItem(props.row)" />
        </q-td>
      </template>
    </q-table>

    <q-dialog v-model="dialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 480px">
        <q-card-section class="text-h6 text-weight-bold">{{ editingId ? 'Edit Catalogue Item' : 'Create Catalogue Item' }}</q-card-section>
        <q-card-section class="scroll" style="max-height: 70vh">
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
            <div class="dmse-schema-title dmse-schema-title-auto">Auto-Generated (Optional Override)</div>
            <q-input v-model="form.sku" outlined dense :label="editingId ? 'SKU (preserved if unchanged)' : 'SKU (auto-generated if blank)'" />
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
                <q-select v-model="form.storage_group" :options="storageGroups" option-value="id" option-label="name" emit-value map-options outlined dense label="Storage Group" clearable />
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
import { onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const items = ref([])
const selected = ref([])
const bulkDeleteOpen = ref(false)
const storageGroups = ref([])
const loading = ref(false)
const search = ref('')
const dialog = ref(false)
const editingId = ref(null)
const form = ref({
  sku: '', name: '', item_type: 'chemical', category: 'Other', default_unit: 'mL', reorder_level: 0,
  is_active: true, cas_number: '', formula: '', hazard_level: 'low', density_g_per_ml: '',
  storage_group: null, ghs_text: '', is_controlled: false, sds_url: ''
})

const pagination = ref({ sortBy: 'name', descending: false, rowsPerPage: 25 })
const sortOptions = [
  { label: 'Name', value: 'name' },
  { label: 'SKU', value: 'sku' },
  { label: 'Type', value: 'item_type' },
  { label: 'CAS', value: 'cas' },
  { label: 'Reorder Level', value: 'reorder_num' }
]

const columns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left', sortable: true },
  { name: 'name', label: 'Name', field: 'name', align: 'left', sortable: true },
  { name: 'item_type', label: 'Type', field: 'item_type', align: 'left', sortable: true },
  { name: 'cas', label: 'CAS', field: (r) => r.chemical_profile?.cas_number || '—', align: 'left', sortable: true },
  { name: 'ghs', label: 'GHS', align: 'left' },
  { name: 'controlled', label: 'Controlled', field: (r) => (r.chemical_profile?.is_controlled ? 1 : 0), align: 'center', sortable: true },
  { name: 'reorder_num', label: 'Reorder', field: (r) => Number(r.reorder_level || 0), format: (v, r) => `${v} ${r.default_unit}`, align: 'right', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

async function loadItems() {
  loading.value = true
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
      sku: form.value.sku,
      name: form.value.name,
      item_type: form.value.item_type,
      category: form.value.category,
      default_unit: form.value.default_unit,
      reorder_level: form.value.reorder_level || 0,
      is_active: form.value.is_active
    }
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
