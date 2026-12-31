<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="Off-Shelf & Out-of-Lab Tracker"
      subtitle="Live whereabouts of chemical bottles currently removed from their home storage shelf."
      v-model:search="search"
      placeholder="Search bottle code, chemical name, destination room, or holder…"
      :has-active-filters="Boolean(search || filterMode !== 'checked_out')"
      @clear-filters="search = ''; filterMode = 'checked_out'; loadCheckouts()"
    >
      <template v-slot:actions>
        <q-btn class="dmse-gradient-btn" icon="qr_code_scanner" label="Scan to Remove / Return" to="/scan" />
      </template>
      <template v-slot:filters>
        <q-btn-toggle
          v-model="filterMode"
          no-caps
          rounded
          unelevated
          toggle-color="primary"
          color="grey-2"
          text-color="dark"
          :options="[
            { label: 'Active', value: 'checked_out' },
            { label: 'Out of Lab', value: 'out_of_lab' },
            { label: 'Overdue', value: 'overdue' },
            { label: 'Returned', value: 'returned' }
          ]"
          @update:model-value="loadCheckouts"
        />
        <q-space />
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="pagination.sortBy" v-model:descending="pagination.descending" />
      </template>
    </FlightsFilterConsole>

    <q-table
      :rows="filteredRows"
      :columns="columns"
      row-key="id"
      :loading="loading"
      v-model:pagination="pagination"
      :grid="$q.screen.lt.md"
      flat
      class="dmse-table"
    >
      <template v-slot:body-cell-container_code="props">
        <q-td :props="props">
          <router-link :to="`/q/${props.row.qr_token}`" class="text-primary text-weight-bold">
            {{ props.row.container_code }}
          </router-link>
          <div class="text-caption text-grey-6">{{ props.row.item_name }}</div>
        </q-td>
      </template>

      <template v-slot:body-cell-scope="props">
        <q-td :props="props">
          <q-badge :color="props.row.removal_scope === 'out_of_lab' ? 'deep-orange' : 'info'">
            {{ props.row.removal_scope === 'out_of_lab' ? 'Out of Lab' : 'Within Lab' }}
          </q-badge>
          <q-badge v-if="props.row.is_overdue" color="negative" class="q-ml-xs">OVERDUE</q-badge>
        </q-td>
      </template>

      <template v-slot:body-cell-whereabouts="props">
        <q-td :props="props">
          <div class="text-weight-medium">{{ props.row.destination_room }}</div>
          <div class="text-caption text-grey-6">Spot: {{ props.row.keeping_spot }}</div>
          <div v-if="props.row.supervisor_name" class="text-caption text-grey-6">Sup: {{ props.row.supervisor_name }}</div>
        </q-td>
      </template>

      <template v-slot:body-cell-actions="props">
        <q-td :props="props">
          <q-btn
            v-if="props.row.status === 'checked_out' && canReturnRow(props.row)"
            size="sm"
            color="positive"
            icon="assignment_return"
            label="Return"
            @click="openReturn(props.row)"
          />
          <q-badge v-else color="grey-7">{{ props.row.status }}</q-badge>
        </q-td>
      </template>
    </q-table>

    <q-dialog v-model="returnDialog">
      <q-card class="dmse-card" style="min-width: 350px">
        <q-card-section class="text-h6 text-weight-bold">Return {{ activeRow?.container_code }}</q-card-section>
        <q-card-section class="q-gutter-sm">
          <div class="row q-col-gutter-sm">
            <q-input v-model="returnAmount" type="number" step="any" min="0" outlined dense label="Amount Used (optional)" class="col-7" />
            <q-input v-model="returnUnit" outlined dense label="Unit" class="col-5" />
          </div>
          <q-input v-model="returnNotes" outlined dense label="Return Notes" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="positive" label="Confirm Return" @click="submitReturn" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'
import FlightsFilterConsole from '../components/FlightsFilterConsole.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const rows = ref([])
const search = ref('')
const loading = ref(false)
const filterMode = ref('checked_out')

const filteredRows = computed(() => {
  const q = (search.value || '').trim().toLowerCase()
  if (!q) return rows.value
  return rows.value.filter((r) =>
    [r.container_code, r.item_name, r.home_lab_code, r.user_full_name, r.username, r.destination_room, r.keeping_spot]
      .some((v) => String(v || '').toLowerCase().includes(q))
  )
})
const pagination = ref({ sortBy: 'expected_return_at', descending: false, rowsPerPage: 20 })
const sortOptions = [
  { label: 'Expected Return', value: 'expected_return_at' },
  { label: 'Bottle', value: 'container_code' },
  { label: 'Home Lab', value: 'home_lab_code' },
  { label: 'Holder', value: 'user' },
  { label: 'Scope', value: 'scope' }
]

const returnDialog = ref(false)
const activeRow = ref(null)
const returnAmount = ref('')
const returnUnit = ref('mL')
const returnNotes = ref('')

const columns = [
  { name: 'container_code', label: 'Bottle', field: 'container_code', align: 'left', sortable: true },
  { name: 'home_lab_code', label: 'Home Lab', field: 'home_lab_code', align: 'left', sortable: true },
  { name: 'user', label: 'Holder', field: (r) => `${r.user_full_name} (${r.username})`, align: 'left', sortable: true },
  { name: 'scope', label: 'Scope', field: 'removal_scope', align: 'left', sortable: true },
  { name: 'whereabouts', label: 'Destination & Keeping Spot', field: 'destination_room', align: 'left', sortable: true },
  { name: 'expected_return_at', label: 'Expected Return', field: (r) => (r.expected_return_at || '').slice(0, 16).replace('T', ' '), align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

function canReturnRow(row) {
  return row.user === auth.user?.id || auth.canReviewLogs
}

async function loadCheckouts() {
  loading.value = true
  try {
    const params = {}
    if (filterMode.value === 'checked_out') params.status = 'checked_out'
    else if (filterMode.value === 'returned') params.status = 'returned'
    else if (filterMode.value === 'out_of_lab') {
      params.status = 'checked_out'
      params.removal_scope = 'out_of_lab'
    } else if (filterMode.value === 'overdue') {
      params.overdue = 'true'
    }
    const { data } = await api.get('/container-checkouts/', { params })
    rows.value = data.results || data
  } finally {
    loading.value = false
  }
}

function openReturn(row) {
  activeRow.value = row
  returnAmount.value = ''
  returnUnit.value = row.container_unit || 'mL'
  returnNotes.value = ''
  returnDialog.value = true
}

async function submitReturn() {
  try {
    await api.post(`/container-checkouts/${activeRow.value.id}/return-bottle/`, {
      consumed_amount: returnAmount.value || null,
      consumed_unit: returnUnit.value,
      return_notes: returnNotes.value
    })
    returnDialog.value = false
    $q.notify({ type: 'positive', message: 'Bottle returned to shelf.' })
    auth.fetchQueueCounts()
    loadCheckouts()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(loadCheckouts)
</script>
