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
        <q-table :rows="alerts.expiring_containers" :columns="expiringColumns" row-key="id" flat class="dmse-table">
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
        <q-table :rows="alerts.low_stock_items" :columns="lowStockColumns" row-key="item_id" flat class="dmse-table" />
      </q-tab-panel>

      <q-tab-panel name="sds" class="q-pa-none">
        <q-table :rows="alerts.outdated_sds" :columns="sdsColumns" row-key="item_id" flat class="dmse-table">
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
        <q-table :rows="controlledRows" :columns="controlledColumns" row-key="id" flat class="dmse-table" />
      </q-tab-panel>

      <q-tab-panel name="stocktakes" class="q-pa-none">
        <div class="row q-gutter-sm q-mb-md" v-if="auth.canReviewLogs">
          <q-select v-model="selectedLab" :options="labs" option-value="id" option-label="code" emit-value map-options dense outlined label="Lab" style="width: 180px" />
          <q-btn color="primary" label="Start Stock-Take" :disable="!selectedLab" @click="startStockTake" />
        </div>
        <q-table :rows="stockTakes" :columns="stockTakeColumns" row-key="id" flat class="dmse-table">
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

const auth = useAuthStore()
const $q = useQuasar()
const tab = ref('expiring')

const alerts = ref({ expiring_containers: [], low_stock_items: [], outdated_sds: [] })
const controlledRows = ref([])
const stockTakes = ref([])
const labs = ref([])
const selectedLab = ref(null)

const expiringColumns = [
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left' },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left' },
  { name: 'expiry_date', label: 'Expiry Date', field: 'expiry_date', align: 'left' },
  { name: 'days', label: 'Status', align: 'center' },
  { name: 'qty', label: 'Balance', field: (r) => `${Number(r.current_quantity)} ${r.unit}`, align: 'right' }
]

const lowStockColumns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left' },
  { name: 'name', label: 'Chemical / Item', field: 'name', align: 'left' },
  { name: 'total_quantity', label: 'Total Stock', field: (r) => `${Number(r.total_quantity)} ${r.unit}`, align: 'right' },
  { name: 'reorder_level', label: 'Reorder Threshold', field: (r) => `${Number(r.reorder_level)} ${r.unit}`, align: 'right' }
]

const sdsColumns = [
  { name: 'sku', label: 'SKU', field: 'sku', align: 'left' },
  { name: 'name', label: 'Chemical', field: 'name', align: 'left' },
  { name: 'cas_number', label: 'CAS', field: (r) => r.cas_number || '—', align: 'left' },
  { name: 'sds_revision_date', label: 'Revision Date', field: (r) => r.sds_revision_date || '—', align: 'left' },
  { name: 'missing_sds', label: 'Issue', align: 'center' }
]

const controlledColumns = [
  { name: 'timestamp', label: 'Timestamp', field: (r) => (r.timestamp || '').slice(0, 16).replace('T', ' '), align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left' },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left' },
  { name: 'chemical_name', label: 'Chemical', field: 'chemical_name', align: 'left' },
  { name: 'entry_type', label: 'Event', field: 'entry_type', align: 'left' },
  { name: 'delta', label: 'Delta', field: (r) => `${Number(r.delta_quantity)} ${r.unit}`, align: 'right' },
  { name: 'after', label: 'Balance', field: (r) => `${Number(r.after_quantity)} ${r.unit}`, align: 'right' },
  { name: 'actor', label: 'Actor', field: 'actor', align: 'left' }
]

const stockTakeColumns = [
  { name: 'id', label: 'ID', field: 'id', align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left' },
  { name: 'status', label: 'Status', field: 'status', align: 'center' },
  { name: 'started_at', label: 'Started', field: (r) => (r.started_at || '').slice(0, 16).replace('T', ' '), align: 'left' },
  { name: 'notes', label: 'Notes', field: 'notes', align: 'left' },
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
