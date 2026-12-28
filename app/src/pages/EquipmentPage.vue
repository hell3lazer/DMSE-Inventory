<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Equipment & Borrowing</div>
        <div class="text-caption text-grey-6">Instruments, glassware assets, and checkout/return tracking.</div>
      </div>
      <q-btn v-if="auth.canAdjustOrImport" color="primary" icon="add" label="Register Equipment" @click="assetDialog = true" />
    </div>

    <q-tabs v-if="!auth.isGuest" v-model="tab" dense align="left" class="text-primary q-mb-md">
      <q-tab name="assets" label="Equipment Assets" />
      <q-tab name="checkouts" label="Borrow / Checkout Records" />
    </q-tabs>

    <q-tab-panels v-model="tab" animated class="bg-transparent">
      <q-tab-panel name="assets" class="q-pa-none">
        <q-table :rows="assets" :columns="assetColumns" row-key="id" flat class="dmse-table" :grid="$q.screen.lt.md">
          <template v-slot:body-cell-status="props">
            <q-td :props="props">
              <q-badge :color="props.row.status === 'available' ? 'positive' : 'warning'">{{ props.row.status }}</q-badge>
            </q-td>
          </template>
          <template v-slot:body-cell-actions="props">
            <q-td :props="props">
              <q-btn v-if="!auth.isGuest && props.row.status === 'available'" size="sm" color="primary" label="Request Borrow" @click="requestBorrow(props.row)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <q-tab-panel name="checkouts" class="q-pa-none">
        <q-table :rows="checkouts" :columns="checkoutColumns" row-key="id" flat class="dmse-table" :grid="$q.screen.lt.md">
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
      <q-card class="dmse-card" style="min-width: 360px">
        <q-card-section class="text-h6 text-weight-bold">Register Equipment Asset</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-select v-model="assetForm.item" :options="equipmentItems" option-value="id" option-label="name" emit-value map-options outlined dense label="Equipment Item" />
          <q-select v-model="assetForm.lab" :options="labs" option-value="id" option-label="code" emit-value map-options outlined dense label="Lab" />
          <q-input v-model="assetForm.asset_tag" outlined dense label="Asset Tag (e.g. EQ-001)" />
          <q-input v-model="assetForm.serial_number" outlined dense label="Serial Number" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Save" @click="saveAsset" />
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

const auth = useAuthStore()
const $q = useQuasar()
const tab = ref('assets')
const assets = ref([])
const checkouts = ref([])
const items = ref([])
const labs = ref([])
const assetDialog = ref(false)
const assetForm = ref({ item: null, lab: null, asset_tag: '', serial_number: '' })

const assetColumns = [
  { name: 'asset_tag', label: 'Asset Tag', field: 'asset_tag', align: 'left', sortable: true },
  { name: 'item_name', label: 'Equipment', field: 'item_name', align: 'left' },
  { name: 'serial_number', label: 'Serial No.', field: (r) => r.serial_number || '—', align: 'left' },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left' },
  { name: 'status', label: 'Status', field: 'status', align: 'center' },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const checkoutColumns = [
  { name: 'asset_tag', label: 'Asset', field: 'asset_tag', align: 'left' },
  { name: 'item_name', label: 'Equipment', field: 'item_name', align: 'left' },
  { name: 'borrower_username', label: 'Borrower', field: 'borrower_username', align: 'left' },
  { name: 'purpose', label: 'Purpose', field: 'purpose', align: 'left' },
  { name: 'status', label: 'Status', field: 'status', align: 'center' },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const equipmentItems = computed(() => items.value.filter((i) => i.item_type === 'equipment' || i.item_type === 'glassware'))

async function loadAll() {
  const reqs = [
    api.get('/equipment-assets/'),
    api.get('/items/'),
    api.get('/labs/')
  ]
  if (!auth.isGuest) {
    reqs.push(api.get('/equipment-checkouts/'))
  }
  const res = await Promise.all(reqs)
  assets.value = res[0].data.results || res[0].data
  items.value = res[1].data.results || res[1].data
  labs.value = res[2].data.results || res[2].data
  checkouts.value = res[3] ? (res[3].data.results || res[3].data) : []
}

async function saveAsset() {
  try {
    await api.post('/equipment-assets/', assetForm.value)
    assetDialog.value = false
    $q.notify({ type: 'positive', message: 'Equipment asset registered.' })
    loadAll()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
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
