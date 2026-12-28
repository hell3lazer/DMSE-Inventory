<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Users & Student Provisioning</div>
        <div class="text-caption text-grey-6">Create student accounts with random passwords, print login slips, or reset credentials.</div>
      </div>
      <div class="row q-gutter-sm">
        <q-btn color="primary" icon="person_add" label="Provision Student" @click="studentDialog = true" />
        <q-btn color="secondary" icon="upload_file" label="Bulk CSV Import" @click="bulkDialog = true" />
      </div>
    </div>

    <q-banner v-if="createdCredentials.length" class="bg-blue-1 text-primary q-mb-md rounded-borders">
      <div class="row items-center justify-between q-gutter-sm">
        <div>
          <strong>{{ createdCredentials.length }} temporary credential(s) generated.</strong>
          Save or print them now — passwords are not stored in plaintext.
        </div>
        <q-btn color="primary" icon="picture_as_pdf" label="Download Credential Slips PDF" @click="downloadSlipsPdf" />
      </div>
      <q-list dense class="q-mt-sm bg-white rounded-borders text-dark">
        <q-item v-for="c in createdCredentials" :key="c.username">
          <q-item-section>
            {{ c.full_name }} ({{ c.student_or_staff_id || '—' }}) — <strong>{{ c.username }}</strong> :
            <code>{{ c.temporary_password }}</code>
          </q-item-section>
        </q-item>
      </q-list>
    </q-banner>

    <q-table :rows="users" :columns="columns" row-key="id" :loading="loading" :grid="$q.screen.lt.md" flat class="dmse-table">
      <template v-slot:body-cell-roles="props">
        <q-td :props="props">
          <q-chip v-for="r in props.row.roles.global_roles" :key="r" dense size="sm" color="primary" text-color="white">{{ r }}</q-chip>
          <q-chip v-for="lr in props.row.roles.lab_roles" :key="lr.id" dense size="sm" color="teal" text-color="white">{{ lr.lab_code }}: {{ lr.role }}</q-chip>
          <q-chip v-if="props.row.is_locked || props.row.is_locked_by_admin" dense size="sm" color="negative" text-color="white" icon="lock">
            {{ props.row.is_locked_by_admin ? 'Admin Locked' : 'Locked' }}
          </q-chip>
        </q-td>
      </template>
      <template v-slot:body-cell-actions="props">
        <q-td :props="props" class="q-gutter-xs">
          <q-btn
            v-if="props.row.is_locked || props.row.is_locked_by_admin || props.row.failed_login_attempts > 0"
            size="sm"
            color="positive"
            icon="lock_open"
            label="Unlock"
            @click="unlockUser(props.row)"
          />
          <q-btn size="sm" outline color="warning" text-color="black" label="Reset Password" @click="resetPw(props.row)" />
        </q-td>
      </template>
    </q-table>

    <q-dialog v-model="studentDialog">
      <q-card class="dmse-card" style="min-width: 360px">
        <q-card-section class="text-h6 text-weight-bold">Provision Student Account</q-card-section>
        <q-card-section class="q-gutter-sm">
          <q-input v-model="studForm.full_name" outlined dense label="Full Name" />
          <q-input v-model="studForm.email" outlined dense label="Email" />
          <q-input v-model="studForm.student_or_staff_id" outlined dense label="Student ID" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create with Random Password" @click="provisionSingle" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="bulkDialog">
      <q-card class="dmse-card" style="min-width: 380px">
        <q-card-section class="text-h6 text-weight-bold">Bulk Provision Students (CSV)</q-card-section>
        <q-card-section class="q-gutter-sm">
          <div class="text-caption text-grey-6">CSV headers: <code>name,student_id,email</code></div>
          <q-file v-model="csvFile" outlined dense label="Select CSV file" accept=".csv" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create Accounts" :disable="!csvFile" @click="provisionBulk" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'

const $q = useQuasar()
const users = ref([])
const loading = ref(false)
const createdCredentials = ref([])

const studentDialog = ref(false)
const studForm = ref({ full_name: '', email: '', student_or_staff_id: '' })

const bulkDialog = ref(false)
const csvFile = ref(null)

const columns = [
  { name: 'username', label: 'Username', field: 'username', align: 'left', sortable: true },
  { name: 'full_name', label: 'Name', field: 'full_name', align: 'left' },
  { name: 'student_or_staff_id', label: 'ID', field: (r) => r.student_or_staff_id || '—', align: 'left' },
  { name: 'email', label: 'Email', field: 'email', align: 'left' },
  { name: 'roles', label: 'Roles', align: 'left' },
  { name: 'actions', label: 'Actions', align: 'center' }
]

async function loadUsers() {
  loading.value = true
  try {
    const { data } = await api.get('/users/')
    users.value = data.results || data
  } finally {
    loading.value = false
  }
}

async function provisionSingle() {
  try {
    const { data } = await api.post('/users/students/provision/', studForm.value)
    createdCredentials.value = [
      {
        username: data.user.username,
        full_name: data.user.full_name,
        student_or_staff_id: data.user.student_or_staff_id,
        email: data.user.email,
        temporary_password: data.temporary_password
      }
    ]
    studentDialog.value = false
    studForm.value = { full_name: '', email: '', student_or_staff_id: '' }
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function provisionBulk() {
  try {
    const fd = new FormData()
    fd.append('file', csvFile.value)
    const { data } = await api.post('/users/students/bulk-import/', fd)
    createdCredentials.value = data.created || []
    bulkDialog.value = false
    csvFile.value = null
    $q.notify({ type: 'positive', message: `Provisioned ${data.created_count} student(s).` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function resetPw(row) {
  try {
    const { data } = await api.post(`/users/${row.id}/reset-password/`)
    createdCredentials.value = [data]
    $q.notify({ type: 'info', message: `Password reset for ${row.username}.` })
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function unlockUser(row) {
  try {
    await api.post(`/users/${row.id}/unlock/`)
    $q.notify({ type: 'positive', message: `Unlocked account ${row.username}.` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function downloadSlipsPdf() {
  const resp = await api.post('/users/credential-slips/', { credentials: createdCredentials.value }, { responseType: 'blob' })
  const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
  const a = document.createElement('a')
  a.href = url
  a.download = 'dmse_credential_slips.pdf'
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(loadUsers)
</script>
