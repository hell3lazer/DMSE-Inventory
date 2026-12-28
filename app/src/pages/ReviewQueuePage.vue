<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Lab Usage Review Queue</div>
        <div class="text-caption text-grey-6">Verify, correct, or reject student chemical usage entries in your labs.</div>
      </div>
      <div class="row q-gutter-sm items-center">
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="pagination.sortBy" v-model:descending="pagination.descending" />
        <q-select
          v-model="statusFilter"
          :options="['submitted', 'verified', 'corrected', 'rejected']"
          dense
          outlined
          label="Status"
          style="width: 160px"
          @update:model-value="loadLogs"
        />
      </div>
    </div>

    <q-table :rows="rows" :columns="columns" row-key="id" :loading="loading" v-model:pagination="pagination" :grid="$q.screen.lt.md" flat class="dmse-table">
      <template v-slot:body-cell-actions="props">
        <q-td :props="props" class="q-gutter-xs">
          <template v-if="props.row.status === 'submitted'">
            <q-btn size="sm" color="positive" label="Verify" @click="verify(props.row)" />
            <q-btn size="sm" color="warning" text-color="black" label="Correct" @click="openCorrect(props.row)" />
            <q-btn size="sm" color="negative" label="Reject" @click="reject(props.row)" />
          </template>
          <q-badge v-else color="grey-7">{{ props.row.status }}</q-badge>
        </q-td>
      </template>
    </q-table>

    <q-dialog v-model="correctDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Correct Usage Amount</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-input v-model="correctedAmount" type="number" step="any" outlined dense label="Corrected Amount" />
          <q-input v-model="correctedUnit" outlined dense label="Unit" />
          <q-input v-model="reviewNote" outlined dense label="Reason / Note" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Save Correction" @click="submitCorrect" />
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
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()
const rows = ref([])
const loading = ref(false)
const statusFilter = ref('submitted')
const pagination = ref({ sortBy: 'created_at', descending: true, rowsPerPage: 20 })
const sortOptions = [
  { label: 'Date', value: 'created_at' },
  { label: 'Student / User', value: 'username' },
  { label: 'Lab', value: 'lab_code' },
  { label: 'Bottle', value: 'container_code' },
  { label: 'Amount', value: 'amount' }
]

const correctDialog = ref(false)
const activeRow = ref(null)
const correctedAmount = ref('')
const correctedUnit = ref('')
const reviewNote = ref('')

const columns = [
  { name: 'created_at', label: 'Date', field: (r) => r.created_at.slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'username', label: 'Student / User', field: 'username', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left', sortable: true },
  { name: 'amount', label: 'Logged', field: (r) => Number(r.amount_container_unit), format: (v, r) => `${v} ${r.container_unit}`, align: 'right', sortable: true },
  { name: 'purpose', label: 'Purpose', field: 'purpose', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

async function loadLogs() {
  loading.value = true
  try {
    const { data } = await api.get('/usage-logs/', { params: { status: statusFilter.value } })
    rows.value = data.results || data
  } finally {
    loading.value = false
  }
}

async function verify(row) {
  try {
    await api.post(`/usage-logs/${row.id}/review/`, { decision: 'verify' })
    $q.notify({ type: 'positive', message: 'Log verified.' })
    auth.fetchQueueCounts()
    loadLogs()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openCorrect(row) {
  activeRow.value = row
  correctedAmount.value = row.amount_container_unit
  correctedUnit.value = row.container_unit
  reviewNote.value = ''
  correctDialog.value = true
}

async function submitCorrect() {
  try {
    await api.post(`/usage-logs/${activeRow.value.id}/review/`, {
      decision: 'correct',
      corrected_amount: correctedAmount.value,
      corrected_unit: correctedUnit.value,
      note: reviewNote.value
    })
    correctDialog.value = false
    $q.notify({ type: 'positive', message: 'Log corrected and ledger updated.' })
    auth.fetchQueueCounts()
    loadLogs()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function reject(row) {
  $q.dialog({
    title: 'Reject Usage Log',
    message: `Reverse ${Number(row.amount_container_unit)} ${row.container_unit} back to ${row.container_code}?`,
    prompt: { model: '', type: 'text', label: 'Reason' },
    cancel: true
  }).onOk(async (note) => {
    try {
      await api.post(`/usage-logs/${row.id}/review/`, { decision: 'reject', note })
      $q.notify({ type: 'info', message: 'Log rejected and stock reversed.' })
      auth.fetchQueueCounts()
      loadLogs()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(loadLogs)
</script>
