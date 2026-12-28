<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Chemical & Item Catalogue</div>
        <div class="text-caption text-grey-6">Department master catalogue with CAS numbers, GHS pictograms, and reorder thresholds.</div>
      </div>
      <div class="row q-gutter-sm">
        <q-input v-model="search" dense outlined clearable placeholder="Search name, CAS, SKU..." debounce="300" @update:model-value="loadItems" />
        <q-btn v-if="auth.canManageCatalogue" color="primary" icon="add" label="Add Chemical / Item" @click="openCreate" />
      </div>
    </div>

    <q-table :rows="items" :columns="columns" row-key="id" :loading="loading" :grid="$q.screen.lt.md" flat class="dmse-table">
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
    </q-table>

    <q-dialog v-model="dialog">
      <q-card class="dmse-card" style="min-width: 420px">
        <q-card-section class="text-h6 text-weight-bold">Create Catalogue Item</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-input v-model="form.name" outlined dense label="Name" />
          <div class="row q-col-gutter-sm">
            <q-select v-model="form.item_type" :options="['chemical', 'glassware', 'equipment', 'consumable']" outlined dense label="Type" class="col-6" />
            <q-input v-model="form.default_unit" outlined dense label="Default Unit" class="col-6" />
          </div>
          <q-input v-model="form.reorder_level" type="number" outlined dense label="Reorder Threshold" />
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
            <q-input v-model="form.sds_url" outlined dense label="SDS URL (optional)" />
          </template>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create" @click="saveItem" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const $q = useQuasar()

const items = ref([])
const storageGroups = ref([])
const loading = ref(false)
const search = ref('')
const dialog = ref(false)
const form = ref({
  name: '', item_type: 'chemical', default_unit: 'mL', reorder_level: 0,
  cas_number: '', formula: '', hazard_level: 'low', density_g_per_ml: '',
  storage_group: null, ghs_text: '', is_controlled: false, sds_url: ''
})

const columns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left' },
  { name: 'name', label: 'Name', field: 'name', align: 'left', sortable: true },
  { name: 'item_type', label: 'Type', field: 'item_type', align: 'left' },
  { name: 'cas', label: 'CAS', field: (r) => r.chemical_profile?.cas_number || '—', align: 'left' },
  { name: 'ghs', label: 'GHS', align: 'left' },
  { name: 'controlled', label: 'Controlled', align: 'center' },
  { name: 'reorder', label: 'Reorder', field: (r) => `${Number(r.reorder_level)} ${r.default_unit}`, align: 'right' }
]

async function loadItems() {
  loading.value = true
  try {
    const { data } = await api.get('/items/', { params: { search: search.value || undefined } })
    items.value = data.results || data
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.value = {
    name: '', item_type: 'chemical', default_unit: 'mL', reorder_level: 0,
    cas_number: '', formula: '', hazard_level: 'low', density_g_per_ml: '',
    storage_group: null, ghs_text: '', is_controlled: false, sds_url: ''
  }
  dialog.value = true
}

async function saveItem() {
  try {
    const payload = {
      name: form.value.name,
      item_type: form.value.item_type,
      default_unit: form.value.default_unit,
      reorder_level: form.value.reorder_level || 0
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
    await api.post('/items/', payload)
    dialog.value = false
    $q.notify({ type: 'positive', message: 'Catalogue item created.' })
    loadItems()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(async () => {
  loadItems()
  const { data } = await api.get('/storage-groups/')
  storageGroups.value = data.results || data
})
</script>
