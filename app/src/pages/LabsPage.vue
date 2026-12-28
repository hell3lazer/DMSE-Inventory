<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Labs & Storage Locations</div>
        <div class="text-caption text-grey-6">Department laboratories, cabinets, and storage compatibility classifications.</div>
      </div>
      <div class="row q-gutter-sm">
        <q-btn v-if="auth.isSysAdmin" color="primary" icon="add" label="Add Lab" @click="labDialog = true" />
        <q-btn v-if="auth.canAdjustOrImport" color="secondary" icon="add_location" label="Add Location" @click="locDialog = true" />
      </div>
    </div>

    <div class="row q-col-gutter-md">
      <div class="col-12 col-md-5">
        <q-card class="dmse-card" flat>
          <q-card-section class="text-subtitle1 text-weight-bold">Department Labs</q-card-section>
          <q-table :rows="labs" :columns="labColumns" row-key="id" flat :grid="$q.screen.lt.md" />
        </q-card>
      </div>
      <div class="col-12 col-md-7">
        <q-card class="dmse-card" flat>
          <q-card-section class="text-subtitle1 text-weight-bold">Cabinets & Storage Locations</q-card-section>
          <q-table :rows="locations" :columns="locationColumns" row-key="id" flat :grid="$q.screen.lt.md" />
        </q-card>
      </div>
    </div>

    <q-dialog v-model="labDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Create Lab</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-input v-model="labForm.code" outlined dense label="Lab Code" />
          <q-input v-model="labForm.name" outlined dense label="Lab Name" />
          <q-input v-model="labForm.building" outlined dense label="Building" />
          <q-input v-model="labForm.room" outlined dense label="Room" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create" @click="createLab" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="locDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Create Storage Location</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-select v-model="locForm.lab" :options="labs" option-value="id" option-label="code" emit-value map-options outlined dense label="Lab" />
          <q-select v-model="locForm.cabinet_type" :options="cabinetTypes" option-value="id" option-label="name" emit-value map-options outlined dense label="Cabinet Type" />
          <q-input v-model="locForm.code" outlined dense label="Location Code" />
          <q-input v-model="locForm.name" outlined dense label="Location Name" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create" @click="createLocation" />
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

const auth = useAuthStore()
const $q = useQuasar()
const labs = ref([])
const locations = ref([])
const cabinetTypes = ref([])

const labColumns = [
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Lab Name', field: 'name', align: 'left' },
  { name: 'room', label: 'Location', field: (r) => [r.building, r.room].filter(Boolean).join(' · ') || '—', align: 'left' },
  { name: 'location_count', label: 'Spots', field: 'location_count', align: 'right' }
]

const locationColumns = [
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'code', label: 'Code', field: 'code', align: 'left' },
  { name: 'name', label: 'Storage Location', field: 'name', align: 'left' },
  { name: 'cabinet_type_name', label: 'Cabinet Type', field: 'cabinet_type_name', align: 'left' }
]

const labDialog = ref(false)
const labForm = ref({ code: '', name: '', building: '', room: '' })

const locDialog = ref(false)
const locForm = ref({ lab: null, cabinet_type: null, code: '', name: '' })

async function loadAll() {
  const [lRes, locRes, cRes] = await Promise.all([api.get('/labs/'), api.get('/locations/'), api.get('/cabinet-types/')])
  labs.value = lRes.data.results || lRes.data
  locations.value = locRes.data.results || locRes.data
  cabinetTypes.value = cRes.data.results || cRes.data
}

async function createLab() {
  try {
    await api.post('/labs/', labForm.value)
    labDialog.value = false
    loadAll()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function createLocation() {
  try {
    await api.post('/locations/', locForm.value)
    locDialog.value = false
    loadAll()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(loadAll)
</script>
