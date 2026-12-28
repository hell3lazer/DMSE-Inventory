<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Containers & Stock</div>
        <div class="text-caption text-grey-6">Manage physical chemical bottles, live whereabouts, and QR labels.</div>
      </div>
      <div class="row q-gutter-sm items-center">
        <q-select
          v-model="labFilter"
          :options="labs"
          option-value="id"
          option-label="code"
          emit-value
          map-options
          clearable
          dense
          outlined
          label="Lab"
          style="min-width: 120px"
          @update:model-value="loadContainers"
        />
        <q-input v-model="search" dense outlined clearable placeholder="Search code, chemical, CAS..." debounce="300" @update:model-value="loadContainers" />
        <q-btn v-if="auth.canReviewLogs" color="primary" icon="add" label="Receive Bottle" @click="openReceive" />
        <q-btn
          v-if="auth.canPrintQR && selected.length > 0"
          color="secondary"
          icon="print"
          :label="`Print QR (${selected.length})`"
          @click="printDialog = true"
        />
        <q-btn
          v-else-if="auth.canPrintQR"
          outline
          color="secondary"
          icon="qr_code_2"
          label="QR Studio"
          to="/qr-labels"
        />
      </div>
    </div>

    <q-table
      :rows="containers"
      :columns="columns"
      row-key="id"
      :loading="loading"
      :selection="auth.canPrintQR ? 'multiple' : 'none'"
      v-model:selected="selected"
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

      <template v-slot:body-cell-whereabouts="props">
        <q-td :props="props">
          <template v-if="props.row.active_checkout">
            <q-badge :color="props.row.active_checkout.is_overdue ? 'negative' : 'warning'" text-color="black">
              {{ props.row.active_checkout.removal_scope === 'out_of_lab' ? 'Out of Lab' : 'Off-Shelf' }}
              <template v-if="!auth.isGuest && props.row.active_checkout.username !== 'redacted'">: {{ props.row.active_checkout.username }}</template>
            </q-badge>
            <div class="text-caption text-grey-6">{{ props.row.active_checkout.destination_room }} · {{ props.row.active_checkout.keeping_spot }}</div>
          </template>
          <span v-else class="text-grey-7">{{ props.row.lab_code }} · {{ props.row.location_name || 'Unassigned' }}</span>
        </q-td>
      </template>

      <template v-slot:body-cell-status="props">
        <q-td :props="props">
          <q-badge :color="statusColor(props.row.status)">{{ props.row.status }}</q-badge>
        </q-td>
      </template>

      <template v-slot:body-cell-actions="props">
        <q-td :props="props" class="q-gutter-xs">
          <q-btn size="sm" flat round dense color="primary" icon="qr_code_2" title="View / Print QR" @click="openQrPreview(props.row)" />
          <q-btn v-if="auth.canReviewLogs" size="sm" flat round dense icon="drive_file_move" title="Move" @click="openTransfer(props.row)" />
          <q-btn v-if="auth.canAdjustOrImport" size="sm" flat round dense icon="tune" title="Adjust Stock" @click="openAdjust(props.row)" />
          <q-btn v-if="auth.canVoidQR" size="sm" flat round dense icon="refresh" title="Void & Rotate QR" @click="rotateQr(props.row)" />
        </q-td>
      </template>
    </q-table>

    <q-dialog v-model="receiveDialog">
      <q-card class="dmse-card" style="min-width: 380px">
        <q-card-section class="text-h6 text-weight-bold">Receive New Bottle / Container</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-select v-model="recv.item" :options="items" option-value="id" option-label="name" emit-value map-options outlined dense label="Chemical / Item" />
          <q-select v-model="recv.lab" :options="labs" option-value="id" option-label="code" emit-value map-options outlined dense label="Lab" />
          <q-select v-model="recv.location" :options="filteredLocations(recv.lab)" option-value="id" option-label="name" emit-value map-options outlined dense label="Storage Location" clearable />
          <div class="row q-col-gutter-sm">
            <q-input v-model="recv.initial_quantity" type="number" step="any" outlined dense label="Quantity" class="col-7" />
            <q-input v-model="recv.unit" outlined dense label="Unit (mL, g...)" class="col-5" />
          </div>
          <q-input v-model="recv.lot_number" outlined dense label="Lot Number" />
          <q-input v-model="recv.expiry_date" type="date" outlined dense label="Expiry Date" stack-label />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Receive" @click="submitReceive" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="printDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Print A4 QR Sticker Sheet</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-select v-model="printPreset" :options="[{label:'Avery L7160 (3×7 = 21/sheet)', value:'avery_l7160'}, {label:'Large Labels (2×5 = 10/sheet)', value:'a4_2x5'}]" emit-value map-options outlined dense label="Sheet Layout" />
          <q-input v-model.number="printOffset" type="number" min="0" outlined dense label="Skip Already-Used Labels (Offset)" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="secondary" icon="picture_as_pdf" label="Download PDF" @click="downloadLabelsPdf" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="transferDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Move {{ activeRow?.container_code }}</q-card-section>
        <q-card-section>
          <q-select v-model="targetLocation" :options="locations" option-value="id" :option-label="(l) => `${l.lab_code} / ${l.name}`" emit-value map-options outlined dense label="Target Location" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Move" @click="submitTransfer" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <QrPreviewDialog v-model="qrPreviewOpen" :container="qrPreviewTarget" @rotated="loadContainers" />
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'
import QrPreviewDialog from '../components/QrPreviewDialog.vue'

const auth = useAuthStore()
const $q = useQuasar()

const containers = ref([])
const selected = ref([])
const loading = ref(false)
const search = ref('')
const labFilter = ref(null)

const items = ref([])
const labs = ref([])
const locations = ref([])

const receiveDialog = ref(false)
const recv = ref({ item: null, lab: null, location: null, initial_quantity: '', unit: 'mL', lot_number: '', expiry_date: '' })

const printDialog = ref(false)
const printPreset = ref('avery_l7160')
const printOffset = ref(0)

const transferDialog = ref(false)
const activeRow = ref(null)
const targetLocation = ref(null)

const qrPreviewOpen = ref(false)
const qrPreviewTarget = ref(null)

const columns = [
  { name: 'container_code', label: 'Bottle / Chemical', field: 'container_code', align: 'left', sortable: true },
  { name: 'whereabouts', label: 'Location / Whereabouts', align: 'left' },
  { name: 'qty', label: 'Balance', field: (r) => `${Number(r.current_quantity)} ${r.unit}`, align: 'right' },
  { name: 'expiry_date', label: 'Expiry', field: (r) => r.expiry_date || '—', align: 'left' },
  { name: 'status', label: 'Status', field: 'status', align: 'center' },
  { name: 'actions', label: 'Actions', align: 'center' }
]

function statusColor(s) {
  return { active: 'positive', empty: 'grey', quarantined: 'warning', disposed: 'negative' }[s] || 'primary'
}

function filteredLocations(labId) {
  return locations.value.filter((l) => !labId || l.lab === labId)
}

async function loadContainers() {
  loading.value = true
  try {
    const { data } = await api.get('/containers/', {
      params: { search: search.value || undefined, lab: labFilter.value || undefined }
    })
    containers.value = data.results || data
  } finally {
    loading.value = false
  }
}

async function loadLookups() {
  const [iRes, lRes, locRes] = await Promise.all([api.get('/items/'), api.get('/labs/'), api.get('/locations/')])
  items.value = iRes.data.results || iRes.data
  labs.value = lRes.data.results || lRes.data
  locations.value = locRes.data.results || locRes.data
}

function openReceive() {
  recv.value = { item: null, lab: null, location: null, initial_quantity: '', unit: 'mL', lot_number: '', expiry_date: '' }
  receiveDialog.value = true
}

function openQrPreview(row) {
  qrPreviewTarget.value = row
  qrPreviewOpen.value = true
}

async function submitReceive() {
  try {
    const payload = { ...recv.value }
    if (!payload.expiry_date) delete payload.expiry_date
    const { data } = await api.post('/containers/', payload)
    receiveDialog.value = false
    $q.notify({ type: data.storage_warning ? 'warning' : 'positive', message: data.storage_warning || `Received ${data.container_code}` })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function downloadLabelsPdf() {
  try {
    const resp = await api.post(
      '/containers/labels/pdf/',
      {
        container_ids: selected.value.map((c) => c.id),
        preset: printPreset.value,
        start_offset: printOffset.value
      },
      { responseType: 'blob' }
    )
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'dmse_qr_labels.pdf'
    a.click()
    URL.revokeObjectURL(url)
    printDialog.value = false
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openTransfer(row) {
  activeRow.value = row
  targetLocation.value = row.location
  transferDialog.value = true
}

async function submitTransfer() {
  try {
    const { data } = await api.post(`/containers/${activeRow.value.id}/transfer/`, { location: targetLocation.value })
    transferDialog.value = false
    $q.notify({ type: data.storage_warning ? 'warning' : 'positive', message: data.storage_warning || 'Container moved.' })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openAdjust(row) {
  $q.dialog({
    title: `Adjust ${row.container_code}`,
    message: `Current: ${Number(row.current_quantity)} ${row.unit}. Enter new physical quantity:`,
    prompt: { model: String(Number(row.current_quantity)), type: 'number' },
    cancel: true
  }).onOk(async (val) => {
    try {
      await api.post(`/containers/${row.id}/adjust/`, { new_quantity: val, note: 'Manual adjustment' })
      $q.notify({ type: 'positive', message: 'Stock adjusted.' })
      loadContainers()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

async function rotateQr(row) {
  $q.dialog({
    title: 'Void & Rotate QR Label',
    message: `Old QR labels for ${row.container_code} will stop working immediately.`,
    cancel: true
  }).onOk(async () => {
    try {
      await api.post(`/containers/${row.id}/rotate-qr/`, { reason: 'Reprint / damaged label' })
      $q.notify({ type: 'info', message: 'QR token rotated. Print a new label.' })
      loadContainers()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(() => {
  loadContainers()
  loadLookups()
})
</script>
