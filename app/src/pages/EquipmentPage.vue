<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="Equipment & Borrowing"
      subtitle="Instruments, glassware assets, and checkout/return tracking."
      v-model:search="search"
      placeholder="Search asset tag, equipment name, serial number, or lab…"
      :has-active-filters="Boolean(search || labFilter || statusFilter)"
      @clear-filters="clearFilters"
    >
      <template v-slot:actions>
        <q-btn
          v-if="auth.canAdjustOrImport && tab === 'assets' && selectedAssets.length > 0"
          color="negative"
          icon="delete_sweep"
          :label="`Delete (${selectedAssets.length})`"
          @click="bulkDeleteOpen = true"
        />
        <q-btn v-if="auth.canAdjustOrImport" class="dmse-gradient-btn" icon="add" label="Register Equipment" @click="openAssetDialog()" />
      </template>

      <template v-slot:filters>
        <q-select
          v-model="labFilter"
          :options="labs"
          option-value="id"
          option-label="code"
          emit-value map-options clearable outlined dense
          label="Lab"
          class="dmse-flights-pill"
          style="min-width: 125px"
        />
        <q-select
          v-if="tab === 'assets'"
          v-model="statusFilter"
          :options="['available', 'checked_out', 'maintenance', 'retired']"
          clearable outlined dense
          label="Status"
          class="dmse-flights-pill"
          style="min-width: 140px"
        />
        <VisualizerSortBar
          v-if="tab === 'assets'"
          :options="assetSortOpts"
          v-model:sort-by="assetPag.sortBy"
          v-model:descending="assetPag.descending"
        />
        <VisualizerSortBar
          v-else
          :options="checkoutSortOpts"
          v-model:sort-by="checkoutPag.sortBy"
          v-model:descending="checkoutPag.descending"
        />
      </template>
    </FlightsFilterConsole>

    <q-tabs v-if="!auth.isGuest" v-model="tab" dense align="left" active-color="accent" indicator-color="accent" class="q-mb-md" no-caps>
      <q-tab name="assets" :label="`Equipment Assets (${filteredAssets.length})`" />
      <q-tab name="checkouts" :label="`Borrow / Checkout Records (${checkouts.length})`" />
    </q-tabs>

    <q-tab-panels v-model="tab" animated class="bg-transparent">
      <q-tab-panel name="assets" class="q-pa-none">
        <q-table
          :rows="filteredAssets"
          :columns="assetColumns"
          row-key="id"
          :selection="auth.canAdjustOrImport ? 'multiple' : 'none'"
          v-model:selected="selectedAssets"
          v-model:pagination="assetPag"
          flat
          class="dmse-table"
          :grid="$q.screen.lt.md"
        >
          <template v-slot:body-cell-status="props">
            <q-td :props="props">
              <q-badge :color="props.row.status === 'available' ? 'positive' : 'warning'">{{ props.row.status }}</q-badge>
            </q-td>
          </template>
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs no-wrap">
              <q-btn v-if="!auth.isGuest && props.row.status === 'available'" size="sm" color="primary" dense class="q-px-sm" label="Borrow" @click="requestBorrow(props.row)" />
              <q-btn v-if="auth.canAdjustOrImport" flat round dense size="sm" color="primary" icon="edit" title="Edit Asset" @click="openAssetDialog(props.row)" />
              <q-btn v-if="auth.canAdjustOrImport" flat round dense size="sm" color="negative" icon="delete_outline" title="Delete Asset" @click="deleteAsset(props.row)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <q-tab-panel name="checkouts" class="q-pa-none">
        <q-table :rows="checkouts" :columns="checkoutColumns" row-key="id" v-model:pagination="checkoutPag" flat class="dmse-table" :grid="$q.screen.lt.md">
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs" v-if="auth.canReviewLogs">
              <q-btn v-if="props.row.status === 'requested'" size="sm" color="positive" label="Approve Checkout" @click="approveCheckout(props.row.id)" />
              <q-btn v-if="props.row.status === 'checked_out'" size="sm" color="secondary" label="Mark Returned" @click="markReturned(props.row.id)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>
    </q-tab-panels>

    <q-dialog v-model="assetDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 440px">
        <q-card-section class="text-h6 text-weight-bold">{{ assetForm.id ? 'Edit Equipment Asset' : 'Register Equipment Asset' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="assetForm.item"
                entity="equipment_item"
                :options="equipmentItems"
                option-value="id"
                option-label="name"
                label="Equipment Item *"
                @created="(it) => items.push(it)"
              />
              <InlineCreateSelect
                v-model="assetForm.lab"
                entity="lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                label="Lab *"
                @created="(l) => labs.push(l)"
              />
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Asset Tag</div>
            <q-input
              v-if="auth.isSysAdmin"
              v-model="assetForm.asset_tag"
              outlined dense
              label="Asset Tag (SysAdmin override — auto-generated if blank)"
            />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ assetForm.id ? `Current Tag: ${assetForm.asset_tag} (override restricted to SysAdmin)` : 'Asset tag auto-assigned (DMSE-EQ-XXXX)' }}
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <q-input v-model="assetForm.serial_number" outlined dense label="Serial Number" />
              <q-select v-model="assetForm.status" :options="['available', 'checked_out', 'maintenance', 'retired']" outlined dense label="Status" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="assetForm.id ? 'Save' : 'Register'" @click="saveAsset" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <BulkDeleteDialog
      v-model="bulkDeleteOpen"
      entity="equipment"
      entity-label="equipment asset(s)"
      :items="selectedAssets"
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
const tab = ref('assets')
const search = ref(String(route.query.search || ''))
const labFilter = ref(null)
const statusFilter = ref(null)
const assets = ref([])
const selectedAssets = ref([])
const bulkDeleteOpen = ref(false)
const checkouts = ref([])
const items = ref([])
const labs = ref([])
const assetDialog = ref(false)
const assetForm = ref({ id: null, item: null, lab: null, asset_tag: '', serial_number: '', status: 'available' })

const assetPag = ref({ sortBy: 'asset_tag', descending: false, rowsPerPage: 20 })
const checkoutPag = ref({ sortBy: 'asset_tag', descending: false, rowsPerPage: 20 })
const assetSortOpts = [{ label: 'Asset Tag', value: 'asset_tag' }, { label: 'Equipment', value: 'item_name' }, { label: 'Lab', value: 'lab_code' }, { label: 'Status', value: 'status' }]
const checkoutSortOpts = [{ label: 'Asset Tag', value: 'asset_tag' }, { label: 'Equipment', value: 'item_name' }, { label: 'Borrower', value: 'borrower_username' }, { label: 'Status', value: 'status' }]

watch(() => route.query.search, (val) => {
  if (val !== undefined) search.value = String(val || '')
})

const assetColumns = [
  { name: 'asset_tag', label: 'Asset Tag', field: 'asset_tag', align: 'left', sortable: true },
  { name: 'item_name', label: 'Equipment', field: 'item_name', align: 'left', sortable: true },
  { name: 'serial_number', label: 'Serial No.', field: (r) => r.serial_number || '—', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'status', label: 'Status', field: 'status', align: 'center', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const checkoutColumns = [
  { name: 'asset_tag', label: 'Asset', field: 'asset_tag', align: 'left', sortable: true },
  { name: 'item_name', label: 'Equipment', field: 'item_name', align: 'left', sortable: true },
  { name: 'borrower_username', label: 'Borrower', field: 'borrower_username', align: 'left', sortable: true },
  { name: 'purpose', label: 'Purpose', field: 'purpose', align: 'left', sortable: true },
  { name: 'status', label: 'Status', field: 'status', align: 'center', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const equipmentItems = computed(() => items.value.filter((i) => i.item_type === 'equipment' || i.item_type === 'glassware'))

const filteredAssets = computed(() => {
  const q = (search.value || '').trim().toLowerCase()
  return assets.value.filter((a) => {
    if (labFilter.value && a.lab !== labFilter.value) return false
    if (statusFilter.value && a.status !== statusFilter.value) return false
    if (!q) return true
    return [a.asset_tag, a.item_name, a.serial_number, a.lab_code].some((v) => String(v || '').toLowerCase().includes(q))
  })
})

function clearFilters() {
  search.value = ''
  labFilter.value = null
  statusFilter.value = null
}

async function loadAll() {
  const reqs = [
    fetchAllPages('/equipment-assets/'),
    fetchAllPages('/items/'),
    fetchAllPages('/labs/')
  ]
  if (!auth.isGuest) reqs.push(fetchAllPages('/equipment-checkouts/'))
  const res = await Promise.all(reqs)
  assets.value = res[0]
  items.value = res[1]
  labs.value = res[2]
  checkouts.value = res[3] || []
}

function onBulkDeleted() {
  selectedAssets.value = []
  loadAll()
}

function openAssetDialog(row = null) {
  assetForm.value = row ? { ...row } : { id: null, item: null, lab: null, asset_tag: '', serial_number: '', status: 'available' }
  assetDialog.value = true
}

async function saveAsset() {
  try {
    const payload = { ...assetForm.value }
    if (!auth.isSysAdmin) delete payload.asset_tag
    if (assetForm.value.id) await api.patch(`/equipment-assets/${assetForm.value.id}/`, payload)
    else await api.post('/equipment-assets/', payload)
    assetDialog.value = false
    $q.notify({ type: 'positive', message: 'Equipment asset saved.' })
    loadAll()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function deleteAsset(row) {
  $q.dialog({
    title: `Delete ${row.asset_tag}?`,
    message: 'Assets with checkout records cannot be deleted.',
    cancel: true,
    ok: { label: 'Delete', color: 'negative' }
  }).onOk(async () => {
    try {
      await api.delete(`/equipment-assets/${row.id}/`)
      $q.notify({ type: 'info', message: `Deleted ${row.asset_tag}.` })
      loadAll()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

function requestBorrow(asset) {
  $q.dialog({
    title: `Borrow ${asset.asset_tag}`,
    message: 'Enter experiment / purpose:',
    prompt: { model: '', type: 'text' },
    cancel: true
  }).onOk(async (purpose) => {
    try {
      await api.post('/equipment-checkouts/', { asset: asset.id, purpose })
      $q.notify({ type: 'positive', message: 'Borrow request submitted.' })
      loadAll()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

async function approveCheckout(id) {
  await api.post(`/equipment-checkouts/${id}/approve-checkout/`, {})
  loadAll()
}

async function markReturned(id) {
  await api.post(`/equipment-checkouts/${id}/mark-returned/`, { condition_on_return: 'Good' })
  loadAll()
}

onMounted(loadAll)
</script>
