<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Compliance, Alerts & Audits</div>
        <div class="text-caption text-grey-6">Expiry monitoring, low-stock alerts, SDS age audits, controlled register, and lab stock-takes.</div>
      </div>
      <div class="row q-gutter-sm">
        <q-btn v-if="auth.canConfirmControlled" color="warning" text-color="black" icon="campaign" label="Run Alert Job" @click="triggerAlerts" />
        <q-btn outline color="primary" icon="download" label="Controlled CSV" @click="downloadRegister('csv')" />
        <q-btn outline color="secondary" icon="picture_as_pdf" label="Controlled PDF" @click="downloadRegister('pdf')" />
      </div>
    </div>

    <q-tabs v-model="tab" dense align="left" class="text-primary q-mb-md">
      <q-tab name="expiring" :label="`Expiring / Expired (${alerts.expiring_containers.length})`" />
      <q-tab name="low" :label="`Low Stock (${alerts.low_stock_items.length})`" />
      <q-tab name="sds" :label="`SDS Audit (${alerts.outdated_sds.length})`" />
      <q-tab name="controlled" label="Controlled Register" />
      <q-tab name="stocktakes" label="Stock-Takes" />
    </q-tabs>

    <q-tab-panels v-model="tab" animated class="bg-transparent">
      <q-tab-panel name="expiring" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="expiringSortOpts" v-model:sort-by="expiringPag.sortBy" v-model:descending="expiringPag.descending" />
        </div>
        <q-table :rows="alerts.expiring_containers" :columns="expiringColumns" row-key="id" v-model:pagination="expiringPag" flat class="dmse-table">
          <template v-slot:body-cell-days="props">
            <q-td :props="props">
              <q-badge :color="props.row.is_expired ? 'negative' : 'warning'" :text-color="props.row.is_expired ? 'white' : 'black'">
                {{ props.row.is_expired ? `Expired ${Math.abs(props.row.days_remaining)}d ago` : `${props.row.days_remaining}d left` }}
              </q-badge>
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <q-tab-panel name="low" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="lowSortOpts" v-model:sort-by="lowPag.sortBy" v-model:descending="lowPag.descending" />
        </div>
        <q-table :rows="alerts.low_stock_items" :columns="lowStockColumns" row-key="item_id" v-model:pagination="lowPag" flat class="dmse-table" />
      </q-tab-panel>

      <q-tab-panel name="sds" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="sdsSortOpts" v-model:sort-by="sdsPag.sortBy" v-model:descending="sdsPag.descending" />
        </div>
        <q-table :rows="alerts.outdated_sds" :columns="sdsColumns" row-key="item_id" v-model:pagination="sdsPag" flat class="dmse-table">
          <template v-slot:body-cell-missing_sds="props">
            <q-td :props="props">
              <q-badge :color="props.row.missing_sds ? 'negative' : 'warning'">
                {{ props.row.missing_sds ? 'Missing SDS' : 'Outdated' }}
              </q-badge>
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <q-tab-panel name="controlled" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="ctrlSortOpts" v-model:sort-by="ctrlPag.sortBy" v-model:descending="ctrlPag.descending" />
        </div>
        <q-table :rows="controlledRows" :columns="controlledColumns" row-key="id" v-model:pagination="ctrlPag" flat class="dmse-table" />
      </q-tab-panel>

      <q-tab-panel name="stocktakes" class="q-pa-none">
        <div class="row justify-between items-center q-gutter-sm q-mb-md">
          <div class="row q-gutter-sm" v-if="auth.canReviewLogs">
            <q-select v-model="selectedLab" :options="labs" option-value="id" option-label="code" emit-value map-options dense outlined label="Lab" style="width: 180px" />
            <q-btn color="primary" label="Start Stock-Take" :disable="!selectedLab" @click="startStockTake" />
          </div>
          <VisualizerSortBar :options="stSortOpts" v-model:sort-by="stPag.sortBy" v-model:descending="stPag.descending" />
        </div>
        <q-table :rows="stockTakes" :columns="stockTakeColumns" row-key="id" v-model:pagination="stPag" flat class="dmse-table">
          <template v-slot:body-cell-actions="props" v-if="auth.canAdjustOrImport">
            <q-td :props="props">
              <q-btn v-if="props.row.status === 'draft'" size="sm" color="positive" label="Sign Off" @click="signOff(props.row.id)" />
              <q-badge v-else color="positive">Signed Off</q-badge>
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>
    </q-tab-panels>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()
const tab = ref('expiring')

const expiringPag = ref({ sortBy: 'expiry_date', descending: false, rowsPerPage: 20 })
const lowPag = ref({ sortBy: 'name', descending: false, rowsPerPage: 20 })
const sdsPag = ref({ sortBy: 'name', descending: false, rowsPerPage: 20 })
const ctrlPag = ref({ sortBy: 'timestamp', descending: true, rowsPerPage: 25 })
const stPag = ref({ sortBy: 'id', descending: true, rowsPerPage: 20 })

const expiringSortOpts = [{ label: 'Expiry Date', value: 'expiry_date' }, { label: 'Days Left', value: 'days' }, { label: 'Bottle', value: 'container_code' }, { label: 'Chemical', value: 'item_name' }, { label: 'Lab', value: 'lab_code' }]
const lowSortOpts = [{ label: 'Name', value: 'name' }, { label: 'SKU', value: 'sku' }, { label: 'Total Stock', value: 'total_quantity' }]
const sdsSortOpts = [{ label: 'Name', value: 'name' }, { label: 'SKU', value: 'sku' }, { label: 'Revision Date', value: 'sds_revision_date' }]
const ctrlSortOpts = [{ label: 'Timestamp', value: 'timestamp' }, { label: 'Lab', value: 'lab_code' }, { label: 'Chemical', value: 'chemical_name' }, { label: 'Event', value: 'entry_type' }]
const stSortOpts = [{ label: 'ID', value: 'id' }, { label: 'Lab', value: 'lab_code' }, { label: 'Status', value: 'status' }, { label: 'Started', value: 'started_at' }]

const alerts = ref({ expiring_containers: [], low_stock_items: [], outdated_sds: [] })
const controlledRows = ref([])
const stockTakes = ref([])
const labs = ref([])
const selectedLab = ref(null)

const expiringColumns = [
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'expiry_date', label: 'Expiry Date', field: 'expiry_date', align: 'left', sortable: true },
  { name: 'days', label: 'Status', field: 'days_remaining', align: 'center', sortable: true },
  { name: 'qty', label: 'Balance', field: (r) => Number(r.current_quantity), format: (v, r) => `${v} ${r.unit}`, align: 'right', sortable: true }
]

const lowStockColumns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left', sortable: true },
  { name: 'name', label: 'Chemical / Item', field: 'name', align: 'left', sortable: true },
  { name: 'total_quantity', label: 'Total Stock', field: (r) => Number(r.total_quantity), format: (v, r) => `${v} ${r.unit}`, align: 'right', sortable: true },
  { name: 'reorder_level', label: 'Reorder Threshold', field: (r) => Number(r.reorder_level), format: (v, r) => `${v} ${r.unit}`, align: 'right', sortable: true }
]

const sdsColumns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left', sortable: true },
  { name: 'name', label: 'Chemical', field: 'name', align: 'left', sortable: true },
  { name: 'cas_number', label: 'CAS', field: (r) => r.cas_number || '—', align: 'left', sortable: true },
  { name: 'sds_revision_date', label: 'Revision Date', field: (r) => r.sds_revision_date || '—', align: 'left', sortable: true },
  { name: 'missing_sds', label: 'Issue', field: (r) => (r.missing_sds ? 1 : 0), align: 'center', sortable: true }
]

const controlledColumns = [
  { name: 'timestamp', label: 'Timestamp', field: (r) => (r.timestamp || '').slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'chemical_name', label: 'Chemical', field: 'chemical_name', align: 'left', sortable: true },
  { name: 'entry_type', label: 'Event', field: 'entry_type', align: 'left', sortable: true },
  { name: 'delta', label: 'Delta', field: (r) => Number(r.delta_quantity), format: (v, r) => `${v} ${r.unit}`, align: 'right', sortable: true },
  { name: 'after', label: 'Balance', field: (r) => Number(r.after_quantity), format: (v, r) => `${v} ${r.unit}`, align: 'right', sortable: true },
  { name: 'actor', label: 'Actor', field: 'actor', align: 'left', sortable: true }
]

const stockTakeColumns = [
  { name: 'id', label: 'ID', field: 'id', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'status', label: 'Status', field: 'status', align: 'center', sortable: true },
  { name: 'started_at', label: 'Started', field: (r) => (r.started_at || '').slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'notes', label: 'Notes', field: 'notes', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

async function loadData() {
  try {
    const [aRes, stRes, lRes] = await Promise.all([
      api.get('/compliance/alerts/'),
      api.get('/stock-takes/'),
      api.get('/labs/')
    ])
    alerts.value = aRes.data
    stockTakes.value = stRes.data.results || stRes.data
    labs.value = lRes.data.results || lRes.data
  } catch {
    // ignore if restricted
  }
  try {
    const { data } = await api.get('/compliance/controlled-register/')
    controlledRows.value = data.results || []
  } catch {
    // LA has no controlled register access
  }
}

async function triggerAlerts() {
  try {
    const { data } = await api.post('/compliance/alerts/', {})
    $q.notify({ type: 'info', message: `Created ${data.notifications_created} alert notification(s).` })
    auth.fetchUnreadCount()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function downloadRegister(format) {
  try {
    const resp = await api.get(`/compliance/controlled-register/?output=${format}`, { responseType: 'blob' })
    const url = URL.createObjectURL(new Blob([resp.data]))
    const a = document.createElement('a')
    a.href = url
    a.download = `controlled_register.${format}`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function startStockTake() {
  try {
    await api.post('/stock-takes/', { lab: selectedLab.value, notes: 'Scheduled count' })
    $q.notify({ type: 'positive', message: 'Stock-take session started.' })
    loadData()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function signOff(id) {
  try {
    await api.post(`/stock-takes/${id}/sign-off/`, {})
    $q.notify({ type: 'positive', message: 'Stock-take signed off.' })
    loadData()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(loadData)
</script>
