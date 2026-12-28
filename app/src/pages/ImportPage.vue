<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">Import & Export Hub</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Manage separate module sheets or combined multi-sheet Excel backups across inventory, labs, storage, equipment, users, and audit records.
        </div>
      </div>
    </div>

    <q-tabs
      v-model="modeTab"
      dense
      align="left"
      active-color="accent"
      indicator-color="accent"
      class="q-mb-md"
    >
      <q-tab name="single" icon="description" label="Single Module" />
      <q-tab name="combined" icon="folder_zip" label="Combined Workbook" />
    </q-tabs>

    <!-- TAB 1: SINGLE MODULE -->
    <q-tab-panels v-model="modeTab" animated class="bg-transparent">
      <q-tab-panel name="single" class="q-pa-none">
        <div class="row q-col-gutter-md">
          <div class="col-12 col-lg-7">
            <q-card class="dmse-card q-pa-md">
              <div class="text-subtitle1 text-weight-bold q-mb-sm">Select Module</div>
              <q-select
                v-model="selectedEntityKey"
                :options="entityOptions"
                option-value="key"
                option-label="label"
                emit-value
                map-options
                outlined
                dense
                class="q-mb-md"
                @update:model-value="clearResults"
              >
                <template v-slot:option="scope">
                  <q-item v-bind="scope.itemProps">
                    <q-item-section>
                      <q-item-label>{{ scope.opt.label }}</q-item-label>
                      <q-item-label caption>Sheet: {{ scope.opt.sheet }}</q-item-label>
                    </q-item-section>
                    <q-item-section side>
                      <q-badge v-if="scope.opt.audit_only" color="grey-7">Export Only</q-badge>
                      <q-badge v-else-if="scope.opt.can_import" color="positive">Import / Export</q-badge>
                      <q-badge v-else color="info">Read / Export</q-badge>
                    </q-item-section>
                  </q-item>
                </template>
              </q-select>

              <template v-if="selectedEntity?.can_import">
                <div class="row items-center justify-between q-mb-sm">
                  <div class="text-subtitle2 text-weight-bold">Import {{ selectedEntity.label }}</div>
                  <div class="q-gutter-xs">
                    <q-btn outline size="sm" color="primary" icon="download" label=".xlsx Template" @click="downloadTemplate(selectedEntityKey, 'xlsx')" />
                    <q-btn outline size="sm" color="secondary" icon="download" label=".csv Template" @click="downloadTemplate(selectedEntityKey, 'csv')" />
                  </div>
                </div>

                <div class="text-caption q-mb-sm" style="color: var(--muted)">
                  Columns: <code>{{ (selectedEntity.headers || []).join(', ') }}</code>
                </div>

                <div class="q-gutter-md">
                  <q-file
                    v-model="singleFile"
                    outlined
                    dense
                    clearable
                    :label="`Select .xlsx or .csv file for ${selectedEntity.label}`"
                    accept=".xlsx,.xlsm,.csv"
                  >
                    <template v-slot:prepend><q-icon name="upload_file" /></template>
                  </q-file>

                  <q-select
                    v-model="existingMode"
                    :options="existingModeOptions"
                    emit-value
                    map-options
                    outlined
                    dense
                    label="Duplicate Record Handling"
                  />

                  <div class="row q-gutter-sm">
                    <q-btn color="secondary" label="Dry-Run Preview" :disable="!singleFile" :loading="loadingImport" @click="runImport(selectedEntityKey, singleFile, true)" />
                    <q-btn class="dmse-gradient-btn" label="Import Now" :disable="!singleFile" :loading="loadingImport" @click="runImport(selectedEntityKey, singleFile, false)" />
                  </div>
                </div>
              </template>

              <q-banner v-else-if="selectedEntity" rounded class="bg-blue-1 text-primary">
                <template v-slot:avatar><q-icon name="info" /></template>
                <strong>{{ selectedEntity.label }}</strong> is available for export only
                <span v-if="selectedEntity.audit_only"> (audit records are immutable).</span>
                <span v-else> under your current role.</span>
              </q-banner>
            </q-card>
          </div>

          <div class="col-12 col-lg-5">
            <q-card class="dmse-card q-pa-md">
              <div class="text-subtitle1 text-weight-bold q-mb-md">Export Selected Module</div>
              <div class="q-gutter-md">
                <q-select
                  v-model="exportLab"
                  :options="labs"
                  option-value="id"
                  :option-label="(l) => `${l.code} - ${l.name}`"
                  emit-value
                  map-options
                  clearable
                  outlined
                  dense
                  label="Filter by Lab (optional)"
                />
                <q-select
                  v-if="selectedEntityKey === 'containers'"
                  v-model="exportStatus"
                  :options="['active', 'quarantined', 'empty', 'disposed']"
                  clearable
                  outlined
                  dense
                  label="Container Status (optional)"
                />
                <q-select
                  v-if="selectedEntityKey === 'containers'"
                  v-model="quantityMode"
                  :options="[
                    { label: 'Current live balances', value: 'current' },
                    { label: 'Initial received quantities', value: 'initial' }
                  ]"
                  emit-value
                  map-options
                  outlined
                  dense
                  label="Quantity Column"
                />

                <q-separator />

                <div class="column q-gutter-sm">
                  <q-btn
                    color="primary"
                    icon="table_view"
                    label="Export .xlsx"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'xlsx')"
                  />
                  <q-btn
                    outline
                    color="primary"
                    icon="description"
                    label="Export .csv"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'csv')"
                  />
                </div>
              </div>
            </q-card>
          </div>
        </div>
      </q-tab-panel>

      <!-- TAB 2: COMBINED WORKBOOK -->
      <q-tab-panel name="combined" class="q-pa-none">
        <div class="row q-col-gutter-md">
          <div class="col-12 col-lg-7">
            <q-card class="dmse-card q-pa-md">
              <div class="row items-center justify-between q-mb-sm">
                <div class="text-subtitle1 text-weight-bold">Import Combined Multi-Sheet Workbook</div>
                <q-btn outline size="sm" color="primary" icon="download" label="Full Blank Template (.xlsx)" @click="downloadTemplate('all', 'xlsx')" />
              </div>
              <div class="text-caption q-mb-md" style="color: var(--muted)">
                Sheets are processed atomically in dependency order:
                <strong>Labs → Locations → Storage Rules → Catalogue → Containers → Equipment → Users & Roles</strong>.
                Audit sheets are ignored during import.
              </div>

              <div class="q-gutter-md">
                <q-file
                  v-model="combinedFile"
                  outlined
                  dense
                  clearable
                  label="Select combined .xlsx workbook"
                  accept=".xlsx,.xlsm"
                >
                  <template v-slot:prepend><q-icon name="upload_file" /></template>
                </q-file>

                <q-select
                  v-model="existingMode"
                  :options="existingModeOptions"
                  emit-value
                  map-options
                  outlined
                  dense
                  label="Duplicate Record Handling"
                />

                <div class="row q-gutter-sm">
                  <q-btn color="secondary" label="Dry-Run All Sheets" :disable="!combinedFile" :loading="loadingImport" @click="runImport('all', combinedFile, true)" />
                  <q-btn class="dmse-gradient-btn" label="Import All Sheets" :disable="!combinedFile" :loading="loadingImport" @click="runImport('all', combinedFile, false)" />
                </div>
              </div>
            </q-card>
          </div>

          <div class="col-12 col-lg-5">
            <q-card class="dmse-card q-pa-md">
              <div class="text-subtitle1 text-weight-bold q-mb-sm">Export Combined Workbook (.xlsx)</div>
              <div class="text-caption q-mb-sm" style="color: var(--muted)">
                Select specific modules to include or leave all checked for a full backup.
              </div>

              <div class="row q-gutter-xs q-mb-sm">
                <q-btn flat dense size="sm" color="primary" label="Select All" @click="selectAllExportEntities" />
                <q-btn flat dense size="sm" color="secondary" label="Importable Only" @click="selectImportableOnly" />
                <q-btn flat dense size="sm" color="grey-7" label="Clear" @click="selectedExportKeys = []" />
              </div>

              <q-list dense bordered class="rounded-borders q-mb-md" style="max-height: 260px; overflow-y: auto">
                <q-item v-for="ent in exportableEntities" :key="ent.key" tag="label" v-ripple>
                  <q-item-section avatar>
                    <q-checkbox v-model="selectedExportKeys" :val="ent.key" dense />
                  </q-item-section>
                  <q-item-section>
                    <q-item-label>{{ ent.label }}</q-item-label>
                    <q-item-label caption>{{ ent.audit_only ? 'Audit sheet (export only)' : 'Import/Export sheet' }}</q-item-label>
                  </q-item-section>
                </q-item>
              </q-list>

              <q-select
                v-model="exportLab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} - ${l.name}`"
                emit-value
                map-options
                clearable
                outlined
                dense
                label="Filter by Lab (optional)"
                class="q-mb-md"
              />

              <q-btn
                color="primary"
                icon="backup"
                class="full-width"
                :label="`Download Workbook (${selectedExportKeys.length} sheets)`"
                :disable="selectedExportKeys.length === 0"
                :loading="loadingExport"
                @click="downloadExport(selectedExportKeys.join(','), 'xlsx')"
              />
            </q-card>
          </div>
        </div>
      </q-tab-panel>
    </q-tab-panels>

    <!-- Created User Credentials Banner -->
    <q-banner v-if="createdCredentials.length" class="bg-blue-1 text-primary q-mt-md rounded-borders">
      <div class="row items-center justify-between q-gutter-sm">
        <div>
          <strong>{{ createdCredentials.length }} new user credential(s) generated.</strong>
          Download and print the slips now — temporary passwords are not stored in plaintext.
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

    <!-- Import Results Card -->
    <q-card v-if="result" class="dmse-card q-mt-md">
      <q-card-section>
        <div class="text-subtitle1 text-weight-bold q-mb-sm">
          {{ result.dry_run ? 'Dry-Run Preview' : 'Import Summary' }} —
          Created: {{ result.imported_count || 0 }} |
          Updated: {{ result.updated_count || 0 }} |
          Skipped: {{ result.skipped_count || 0 }} |
          Errors: {{ result.error_count || 0 }}
        </div>

        <!-- Combined Sheet Summary -->
        <template v-if="result.mode === 'combined' && result.sheets">
          <q-table
            :rows="result.sheets"
            :columns="sheetColumns"
            row-key="entity"
            flat
            dense
            class="dmse-table q-mb-md"
          />
          <template v-for="sh in result.sheets" :key="sh.entity">
            <div v-if="sh.errors?.length" class="q-mb-sm">
              <div class="text-caption text-weight-bold text-negative q-mb-xs">Errors in {{ sh.sheet }}</div>
              <q-banner v-for="(e, idx) in sh.errors" :key="idx" class="bg-red-1 text-negative q-mb-xs rounded-borders" dense>
                Row {{ e.row }}: {{ e.error }}
              </q-banner>
            </div>
          </template>
        </template>

        <!-- Single Entity Errors & Preview -->
        <template v-else>
          <div v-if="result.errors?.length" class="q-mb-sm">
            <q-banner v-for="(e, idx) in result.errors" :key="idx" class="bg-red-1 text-negative q-mb-xs rounded-borders" dense>
              Row {{ e.row }}: {{ e.error }}
            </q-banner>
          </div>

          <q-table
            v-if="result.preview?.length"
            :rows="result.preview"
            :columns="dynamicPreviewColumns"
            row-key="row"
            flat
            dense
            class="dmse-table"
          />
        </template>
      </q-card-section>
    </q-card>
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'

const $q = useQuasar()

const modeTab = ref('single')
const entities = ref([])
const selectedEntityKey = ref('containers')
const selectedExportKeys = ref([])

const singleFile = ref(null)
const combinedFile = ref(null)
const existingMode = ref('skip')
const loadingImport = ref(false)
const result = ref(null)
const createdCredentials = ref([])

const labs = ref([])
const exportLab = ref(null)
const exportStatus = ref(null)
const quantityMode = ref('current')
const loadingExport = ref(false)

const existingModeOptions = [
  { label: 'Skip existing records (safe round-trip)', value: 'skip' },
  { label: 'Update existing records', value: 'update' },
  { label: 'Error if record already exists', value: 'error' }
]

const sheetColumns = [
  { name: 'sheet', label: 'Sheet', field: 'sheet', align: 'left' },
  { name: 'valid_count', label: 'Valid', field: 'valid_count', align: 'right' },
  { name: 'imported_count', label: 'Created', field: 'imported_count', align: 'right' },
  { name: 'updated_count', label: 'Updated', field: 'updated_count', align: 'right' },
  { name: 'skipped_count', label: 'Skipped', field: 'skipped_count', align: 'right' },
  { name: 'error_count', label: 'Errors', field: 'error_count', align: 'right' }
]

const entityOptions = computed(() => entities.value)
const exportableEntities = computed(() => entities.value.filter((e) => e.can_export))
const selectedEntity = computed(() => entities.value.find((e) => e.key === selectedEntityKey.value) || null)

const dynamicPreviewColumns = computed(() => {
  const rows = result.value?.preview || []
  if (!rows.length) return []
  const keys = Object.keys(rows[0]).slice(0, 8)
  return keys.map((k) => ({
    name: k,
    label: k.replace(/_/g, ' '),
    field: (r) => {
      const v = r[k]
      if (v === null || v === undefined || v === '') return '—'
      if (typeof v === 'object') return JSON.stringify(v)
      return String(v)
    },
    align: 'left'
  }))
})

function clearResults() {
  result.value = null
  createdCredentials.value = []
}

function selectAllExportEntities() {
  selectedExportKeys.value = exportableEntities.value.map((e) => e.key)
}

function selectImportableOnly() {
  selectedExportKeys.value = exportableEntities.value.filter((e) => !e.audit_only).map((e) => e.key)
}

function triggerBlobDownload(data, fallbackName, headers = {}) {
  const disp = headers['content-disposition'] || ''
  const m = disp.match(/filename="?([^"]+)"?/)
  const filename = m ? m[1] : fallbackName
  const url = URL.createObjectURL(new Blob([data]))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

async function downloadTemplate(entityKey, fmt) {
  try {
    const resp = await api.get('/data-exchange/template/', {
      params: { entity: entityKey, output: fmt },
      responseType: 'blob'
    })
    triggerBlobDownload(resp.data, `dmse_${entityKey}_template.${fmt}`, resp.headers)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to download template') })
  }
}

async function runImport(entityKey, fileObj, dryRun) {
  if (!fileObj) return
  loadingImport.value = true
  try {
    const fd = new FormData()
    fd.append('file', fileObj)
    const { data } = await api.post(
      `/data-exchange/import/?entity=${entityKey}&dry_run=${dryRun}&existing_mode=${existingMode.value}`,
      fd,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    )
    result.value = data
    createdCredentials.value = data.created_credentials || []
    if (!dryRun && !data.error_count) {
      $q.notify({
        type: 'positive',
        message: `Import complete: ${data.imported_count || 0} created, ${data.updated_count || 0} updated, ${data.skipped_count || 0} skipped.`
      })
    } else if (data.error_count) {
      $q.notify({
        type: 'warning',
        message: `${data.error_count} error(s) found. No changes were committed.`
      })
    }
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Import failed') })
  } finally {
    loadingImport.value = false
  }
}

async function downloadExport(entitiesParam, output) {
  loadingExport.value = true
  try {
    const resp = await api.get('/data-exchange/export/', {
      params: {
        entities: entitiesParam,
        output,
        lab: exportLab.value || undefined,
        status: exportStatus.value || undefined,
        quantity_mode: quantityMode.value
      },
      responseType: 'blob'
    })
    const stamp = new Date().toISOString().slice(0, 10)
    triggerBlobDownload(resp.data, `dmse_export_${stamp}.${output}`, resp.headers)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Export failed') })
  } finally {
    loadingExport.value = false
  }
}

async function downloadSlipsPdf() {
  try {
    const resp = await api.post('/users/credential-slips/', { credentials: createdCredentials.value }, { responseType: 'blob' })
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'dmse_credential_slips.pdf'
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(async () => {
  try {
    const [eRes, lRes] = await Promise.all([
      api.get('/data-exchange/entities/'),
      api.get('/labs/')
    ])
    entities.value = eRes.data.entities || []
    if (entities.value.length && !entities.value.some((e) => e.key === selectedEntityKey.value)) {
      selectedEntityKey.value = entities.value[0].key
    }
    selectAllExportEntities()
    labs.value = lRes.data.results || lRes.data
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to load data exchange modules') })
  }
})
</script>
