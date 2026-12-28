<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Controlled Substance Confirmations</div>
        <div class="text-caption text-grey-6">Chemist approval queue for controlled chemical usage and bottle removals.</div>
      </div>
    </div>

    <q-tabs v-model="tab" dense align="left" class="text-primary q-mb-md">
      <q-tab name="usage" :label="`Usage Requests (${usageRows.length})`" />
      <q-tab name="checkouts" :label="`Off-Shelf / Out-of-Lab Removals (${checkoutRows.length})`" />
    </q-tabs>

    <q-tab-panels v-model="tab" animated class="bg-transparent">
      <q-tab-panel name="usage" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="usageSortOpts" v-model:sort-by="usagePag.sortBy" v-model:descending="usagePag.descending" />
        </div>
        <q-table :rows="usageRows" :columns="usageColumns" row-key="id" :loading="loading" v-model:pagination="usagePag" flat class="dmse-table">
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs">
              <q-btn size="sm" color="positive" label="Confirm & Deduct" @click="decideUsage(props.row, true)" />
              <q-btn size="sm" color="negative" label="Reject" @click="decideUsage(props.row, false)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <q-tab-panel name="checkouts" class="q-pa-none">
        <div class="row justify-end q-mb-sm">
          <VisualizerSortBar :options="chkSortOpts" v-model:sort-by="chkPag.sortBy" v-model:descending="chkPag.descending" />
        </div>
        <q-table :rows="checkoutRows" :columns="checkoutColumns" row-key="id" :loading="loading" v-model:pagination="chkPag" flat class="dmse-table">
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs">
              <q-btn size="sm" color="positive" label="Approve Removal" @click="decideCheckout(props.row, true)" />
              <q-btn size="sm" color="negative" label="Reject" @click="decideCheckout(props.row, false)" />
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
const tab = ref('usage')
const usageRows = ref([])
const checkoutRows = ref([])
const loading = ref(false)
const usagePag = ref({ sortBy: 'created_at', descending: true, rowsPerPage: 20 })
const chkPag = ref({ sortBy: 'created_at', descending: true, rowsPerPage: 20 })
const usageSortOpts = [{ label: 'Requested', value: 'created_at' }, { label: 'Requester', value: 'username' }, { label: 'Lab', value: 'lab_code' }, { label: 'Amount', value: 'amount' }]
const chkSortOpts = [{ label: 'Requested', value: 'created_at' }, { label: 'Requester', value: 'username' }, { label: 'Bottle', value: 'container_code' }, { label: 'Scope', value: 'removal_scope' }]

const usageColumns = [
  { name: 'created_at', label: 'Requested', field: (r) => r.created_at.slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'username', label: 'Requester', field: 'username', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left', sortable: true },
  { name: 'amount', label: 'Amount', field: (r) => Number(r.amount_entered), format: (v, r) => `${v} ${r.unit_entered}`, align: 'right', sortable: true },
  { name: 'purpose', label: 'Purpose', field: 'purpose', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const checkoutColumns = [
  { name: 'created_at', label: 'Requested', field: (r) => r.created_at.slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'username', label: 'Requester', field: 'username', align: 'left', sortable: true },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left', sortable: true },
  { name: 'removal_scope', label: 'Scope', field: (r) => (r.removal_scope === 'out_of_lab' ? 'Out of Lab' : 'Within Lab'), align: 'left', sortable: true },
  { name: 'destination_room', label: 'Destination / Spot', field: (r) => `${r.destination_room} (${r.keeping_spot})`, align: 'left', sortable: true },
  { name: 'supervisor_name', label: 'Supervisor', field: (r) => r.supervisor_name || '—', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

async function loadPending() {
  loading.value = true
  try {
    const [uRes, cRes] = await Promise.all([
      api.get('/usage-logs/', { params: { status: 'pending_chemist' } }),
      api.get('/container-checkouts/', { params: { status: 'pending_chemist' } })
    ])
    usageRows.value = uRes.data.results || uRes.data
    checkoutRows.value = cRes.data.results || cRes.data
  } finally {
    loading.value = false
  }
}

function decideUsage(row, approve) {
  $q.dialog({
    title: approve ? 'Confirm Controlled Usage' : 'Reject Controlled Request',
    message: `${row.username} requested ${Number(row.amount_entered)} ${row.unit_entered} of ${row.item_name}.`,
    prompt: { model: '', type: 'text', label: 'Chemist Note (optional)' },
    cancel: true
  }).onOk(async (note) => {
    try {
      const action = approve ? 'chemist-confirm' : 'chemist-reject'
      await api.post(`/usage-logs/${row.id}/${action}/`, { note })
      $q.notify({ type: approve ? 'positive' : 'warning', message: approve ? 'Confirmed and stock deducted.' : 'Request rejected.' })
      auth.fetchQueueCounts()
      loadPending()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

function decideCheckout(row, approve) {
  $q.dialog({
    title: approve ? 'Approve Controlled Bottle Removal' : 'Reject Controlled Bottle Removal',
    message: `${row.username} requested taking ${row.container_code} (${row.item_name}) to ${row.destination_room} (${row.keeping_spot}).`,
    prompt: { model: '', type: 'text', label: 'Chemist Note (optional)' },
    cancel: true
  }).onOk(async (note) => {
    try {
      const action = approve ? 'chemist-confirm' : 'chemist-reject'
      await api.post(`/container-checkouts/${row.id}/${action}/`, { note })
      $q.notify({ type: approve ? 'positive' : 'warning', message: approve ? 'Bottle removal approved.' : 'Removal rejected.' })
      auth.fetchQueueCounts()
      loadPending()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(loadPending)
</script>
