<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">My Usage Logs</div>
        <div class="text-caption text-grey-6">Personal chemical consumption entries and review statuses.</div>
      </div>
      <div class="row q-gutter-sm items-center">
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="pagination.sortBy" v-model:descending="pagination.descending" />
        <q-btn color="primary" icon="qr_code_scanner" label="Scan Bottle" to="/scan" />
      </div>
    </div>

    <q-table
      :rows="rows"
      :columns="columns"
      row-key="id"
      :loading="loading"
      v-model:pagination="pagination"
      :grid="$q.screen.lt.md"
      flat
      class="dmse-table"
    >
      <template v-slot:body-cell-status="props">
        <q-td :props="props">
          <q-badge :color="statusColor(props.row.status)">{{ props.row.status }}</q-badge>
        </q-td>
      </template>
    </q-table>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../services/api'
import { useAuthStore } from '../stores/auth'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const rows = ref([])
const loading = ref(false)
const pagination = ref({ sortBy: 'created_at', descending: true, rowsPerPage: 20 })
const sortOptions = [
  { label: 'Date', value: 'created_at' },
  { label: 'Bottle', value: 'container_code' },
  { label: 'Chemical', value: 'item_name' },
  { label: 'Amount', value: 'amount' },
  { label: 'Status', value: 'status' }
]

const columns = [
  { name: 'created_at', label: 'Date', field: (r) => r.created_at.slice(0, 16).replace('T', ' '), sortable: true, align: 'left' },
  { name: 'container_code', label: 'Bottle', field: 'container_code', sortable: true, align: 'left' },
  { name: 'item_name', label: 'Chemical', field: 'item_name', sortable: true, align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', sortable: true, align: 'left' },
  { name: 'amount', label: 'Amount', field: (r) => Number(r.amount_entered), format: (v, r) => `${v} ${r.unit_entered}`, sortable: true, align: 'right' },
  { name: 'purpose', label: 'Purpose', field: 'purpose', sortable: true, align: 'left' },
  { name: 'status', label: 'Status', field: 'status', sortable: true, align: 'center' }
]

function statusColor(s) {
  return {
    pending_chemist: 'deep-orange',
    submitted: 'blue',
    verified: 'positive',
    corrected: 'purple',
    rejected: 'negative'
  }[s] || 'grey'
}

onMounted(async () => {
  loading.value = true
  try {
    const { data } = await api.get('/usage-logs/', { params: { user: auth.user?.id } })
    rows.value = data.results || data
  } finally {
    loading.value = false
  }
})
</script>
