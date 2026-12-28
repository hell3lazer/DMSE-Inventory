<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">My Usage Logs</div>
        <div class="text-caption text-grey-6">Personal chemical consumption entries and review statuses.</div>
      </div>
      <q-btn color="primary" icon="qr_code_scanner" label="Scan Bottle" to="/scan" />
    </div>

    <q-table
      :rows="rows"
      :columns="columns"
      row-key="id"
      :loading="loading"
      :grid="$q.screen.lt.md"
      flat
      class="dmse-table"
      :pagination="{ rowsPerPage: 20 }"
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

const auth = useAuthStore()
const rows = ref([])
const loading = ref(false)

const columns = [
  { name: 'created_at', label: 'Date', field: (r) => r.created_at.slice(0, 16).replace('T', ' '), sortable: true, align: 'left' },
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left' },
  { name: 'item_name', label: 'Chemical', field: 'item_name', align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left' },
  { name: 'amount', label: 'Amount', field: (r) => `${Number(r.amount_entered)} ${r.unit_entered}`, align: 'right' },
  { name: 'purpose', label: 'Purpose', field: 'purpose', align: 'left' },
  { name: 'status', label: 'Status', field: 'status', align: 'center' }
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
