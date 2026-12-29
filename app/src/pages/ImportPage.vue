<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">Import & Export Hub</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Merge by ID/Code, overwrite matched rows, export live data in exact import template format, and round-trip QR URLs cleanly.
        </div>
      </div>
    </div>

    <q-tabs v-model="modeTab" dense align="left" active-color="accent" indicator-color="accent" class="q-mb-md" no-caps>
      <q-tab name="single" icon="description" label="Single Module" />
      <q-tab name="combined" icon="folder_zip" label="Combined Workbook" />
      <q-tab v-if="auth.isSysAdmin" name="reset" icon="delete_forever" label="Database Reset (Danger Zone)" class="text-negative" />
    </q-tabs>

    <q-tab-panels v-model="modeTab" animated class="bg-transparent">
      <!-- TAB 1: SINGLE MODULE -->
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
                    <q-btn outline size="sm" color="primary" icon="download" label="Blank .xlsx Template" @click="downloadTemplate(selectedEntityKey, 'xlsx')" />
                    <q-btn outline size="sm" color="secondary" icon="download" label="Blank .csv Template" @click="downloadTemplate(selectedEntityKey, 'csv')" />
                  </div>
                </div>

                <div class="q-mb-md q-gutter-y-xs">
                  <div v-if="selectedEntity.required_headers?.length" class="row items-center q-gutter-xs">
                    <span class="text-caption text-weight-bold text-negative" style="min-width: 112px">Required *:</span>
                    <q-badge v-for="h in selectedEntity.required_headers" :key="`req-${h}`" color="red-1" text-color="negative" class="q-px-xs">
                      {{ h }}
                    </q-badge>
                  </div>
                  <div v-if="selectedEntity.auto_headers?.length" class="row items-center q-gutter-xs">
                    <span class="text-caption text-weight-bold text-primary" style="min-width: 112px">Auto-Generated:</span>
                    <q-badge v-for="h in selectedEntity.auto_headers" :key="`auto-${h}`" color="indigo-1" text-color="primary" class="q-px-xs">
                      {{ h }}
                    </q-badge>
                  </div>
                  <div v-if="selectedEntity.optional_headers?.length" class="row items-center q-gutter-xs">
                    <span class="text-caption text-weight-bold" style="min-width: 112px; color: var(--muted)">Optional:</span>
                    <q-badge v-for="h in selectedEntity.optional_headers" :key="`opt-${h}`" color="grey-2" text-color="grey-8" class="q-px-xs">
                      {{ h }}
                    </q-badge>
                  </div>
                  <div class="text-caption q-pt-xs" style="color: var(--muted)">
                    Blank <code>sku</code> / <code>container_code</code> auto-generate sequentially. Copied <code>qr_url</code> values on blank-code rows are safely ignored so new bottles never share the same code.
                  </div>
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
                    label="Import Mode (Matched IDs / Codes)"
                  />

                  <q-checkbox
                    v-if="auth.isSysAdmin && existingMode === 'overwrite'"
                    v-model="replaceMissing"
                    color="negative"
                    label="Replace Entire Table (remove/retire records missing from uploaded file)"
                  />

                  <div class="row q-gutter-sm">
                    <q-btn color="secondary" label="Dry-Run Preview" :disable="!singleFile" :loading="loadingImport" @click="runImport(selectedEntityKey, singleFile, true)" />
                    <q-btn class="dmse-gradient-btn" label="Import Now" :disable="!singleFile" :loading="loadingImport" @click="confirmAndImport(selectedEntityKey, singleFile)" />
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
                    v-if="selectedEntity && !selectedEntity.audit_only"
                    class="dmse-gradient-btn"
                    icon="sync"
                    label="Export Current Data in Import Template Format (.xlsx)"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'xlsx', true)"
                  />
                  <q-btn
                    v-if="selectedEntity && !selectedEntity.audit_only"
                    outline
                    color="accent"
                    icon="description"
                    label="Export Current Data in Template Format (.csv)"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'csv', true)"
                  />
                  <q-btn
                    color="primary"
                    icon="table_view"
                    label="Export .xlsx"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'xlsx', false)"
                  />
                  <q-btn
                    outline
                    color="primary"
                    icon="description"
                    label="Export .csv"
                    :disable="!selectedEntity?.can_export"
                    :loading="loadingExport"
                    @click="downloadExport(selectedEntityKey, 'csv', false)"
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
                  label="Import Mode (Matched IDs / Codes)"
                />

                <q-checkbox
                  v-if="auth.isSysAdmin && existingMode === 'overwrite'"
                  v-model="replaceMissing"
                  color="negative"
                  label="Replace Entire Table for included sheets (remove/retire missing records)"
                />

                <div class="row q-gutter-sm">
                  <q-btn color="secondary" label="Dry-Run All Sheets" :disable="!combinedFile" :loading="loadingImport" @click="runImport('all', combinedFile, true)" />
                  <q-btn class="dmse-gradient-btn" label="Import All Sheets" :disable="!combinedFile" :loading="loadingImport" @click="confirmAndImport('all', combinedFile)" />
                </div>
              </div>
            </q-card>
          </div>

          <div class="col-12 col-lg-5">
            <q-card class="dmse-card q-pa-md">
              <div class="text-subtitle1 text-weight-bold q-mb-sm">Export Combined Workbook (.xlsx)</div>
              <div class="text-caption q-mb-sm" style="color: var(--muted)">
                Select specific modules to include or export all importable data in exact 1:1 import template format.
              </div>

              <div class="row q-gutter-xs q-mb-sm">
                <q-btn flat dense size="sm" color="primary" label="Select All" @click="selectAllExportEntities" />
                <q-btn flat dense size="sm" color="secondary" label="Importable Only" @click="selectImportableOnly" />
                <q-btn flat dense size="sm" color="grey-7" label="Clear" @click="selectedExportKeys = []" />
              </div>

              <q-list dense bordered class="rounded-borders q-mb-md" style="max-height: 240px; overflow-y: auto">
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
                class="q-mb-sm"
              />

              <div class="column q-gutter-sm">
                <q-btn
                  class="dmse-gradient-btn full-width"
                  icon="sync"
                  label="Export All Data in Import Template Format (.xlsx)"
                  :loading="loadingExport"
                  @click="downloadExport('all', 'xlsx', true)"
                />
                <q-btn
                  color="primary"
                  icon="backup"
                  class="full-width"
                  :label="`Download Selected Workbook (${selectedExportKeys.length} sheets)`"
                  :disable="selectedExportKeys.length === 0"
                  :loading="loadingExport"
                  @click="downloadExport(selectedExportKeys.join(','), 'xlsx', false)"
                />
              </div>
            </q-card>
          </div>
        </div>
      </q-tab-panel>

      <!-- TAB 3: SYSADMIN DATABASE RESET (DANGER ZONE) -->
      <q-tab-panel v-if="auth.isSysAdmin" name="reset" class="q-pa-none">
        <q-card class="dmse-card q-pa-md" style="max-width: 720px; border-left: 4px solid #c10015">
          <div class="row items-center justify-between q-gutter-sm q-mb-sm">
            <div>
              <div class="text-h6 text-weight-bold text-negative">Database Purge / Factory Reset</div>
              <div class="text-caption" style="color: var(--muted)">
                Irreversibly clears records from PostgreSQL. Always download a full backup first.
              </div>
            </div>
            <q-btn
              outline
              color="primary"
              icon="backup"
              label="Download Full Backup (.xlsx) First"
              :loading="loadingExport"
              @click="downloadExport('all', 'xlsx', false)"
            />
          </div>

          <q-separator class="q-my-md" />

          <div class="q-gutter-sm q-mb-md">
            <q-option-group
              v-model="resetScope"
              color="negative"
              :options="[
                {
                  label: 'Purge Inventory & Logs (Keep Users, Roles, Labs, Locations & Storage Rules)',
                  value: 'inventory_and_logs'
                },
                {
                  label: 'Full Factory Reset (Wipe Everything — Keep ONLY My Current SysAdmin Account)',
                  value: 'full_factory_reset'
                }
              ]"
            />

            <q-banner rounded class="bg-red-1 text-negative">
              <template v-slot:avatar><q-icon name="warning" /></template>
              <template v-if="resetScope === 'inventory_and_logs'">
                This permanently deletes <strong>all containers, pre-printed QRs, catalogue items, suppliers, equipment assets/checkouts, usage logs, off-shelf checkouts, stock-takes, ledger entries, and notifications</strong>. Users, labs, and storage locations will be preserved.
              </template>
              <template v-else>
                This permanently deletes <strong>ALL inventory, catalogue, equipment, labs, locations, cabinet types, storage rules, audit logs, and every user account except <code>{{ auth.user?.username }}</code></strong>.
              </template>
            </q-banner>
          </div>

          <div class="dmse-schema-section dmse-schema-section-required q-gutter-y-sm">
            <div class="dmse-schema-title dmse-schema-title-required">Confirmation Safeguards *</div>
            <q-input
              v-model="resetConfirmPhrase"
              outlined
              dense
              label='Type "PURGE DATABASE" exactly to confirm *'
              placeholder="PURGE DATABASE"
            />
            <q-input
              v-model="resetPassword"
              type="password"
              outlined
              dense
              label="Enter your current SysAdmin password *"
            />
          </div>

          <q-btn
            class="q-mt-md"
            color="negative"
            icon="delete_forever"
            :label="resetScope === 'full_factory_reset' ? 'Execute Full Factory Reset' : 'Purge Inventory & Logs'"
            :disable="resetConfirmPhrase.trim() !== 'PURGE DATABASE' || !resetPassword"
            :loading="resettingDb"
            @click="executeDatabaseReset"
          />

          <q-card v-if="resetResult" flat bordered class="q-mt-md q-pa-sm bg-grey-1 text-dark">
            <div class="text-subtitle2 text-weight-bold text-positive q-mb-xs">
              Reset complete — Preserved: {{ resetResult.preserved }}
            </div>
            <div class="row q-gutter-xs">
              <q-chip v-for="(cnt, key) in resetResult.cleared_counts" :key="key" dense size="sm" color="white" text-color="dark">
                {{ key }}: {{ cnt }} cleared
              </q-chip>
            </div>
          </q-card>
        </q-card>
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
        <div class="row items-center justify-between q-mb-sm">
          <div class="text-subtitle1 text-weight-bold">
            {{ result.dry_run ? 'Dry-Run Preview' : 'Import Summary' }} —
            Created: {{ result.imported_count || 0 }} |
            Updated: {{ result.updated_count || 0 }} |
            Skipped: {{ result.skipped_count || 0 }} |
            Removed/Retired: {{ result.removed_count || 0 }} |
            Errors: {{ result.error_count || 0 }}
          </div>
          <VisualizerSortBar
            v-if="result.mode === 'combined' && result.sheets?.length"
            :options="sheetSortOpts"
            v-model:sort-by="sheetPag.sortBy"
            v-model:descending="sheetPag.descending"
          />
        </div>

        <template v-if="result.mode === 'combined' && result.sheets">
          <q-table
            :rows="result.sheets"
            :columns="sheetColumns"
            row-key="entity"
            v-model:pagination="sheetPag"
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
            <div v-if="sh.warnings?.length" class="q-mb-sm">
              <div class="text-caption text-weight-bold text-amber-10 q-mb-xs">Warnings in {{ sh.sheet }}</div>
              <q-banner v-for="(w, idx) in sh.warnings" :key="`w-${idx}`" class="bg-amber-1 text-dark q-mb-xs rounded-borders" dense>
                Row {{ w.row }}: {{ w.warning }}
              </q-banner>
            </div>
          </template>
        </template>

        <template v-else>
          <div v-if="result.errors?.length" class="q-mb-sm">
            <q-banner v-for="(e, idx) in result.errors" :key="idx" class="bg-red-1 text-negative q-mb-xs rounded-borders" dense>
              Row {{ e.row }}: {{ e.error }}
            </q-banner>
          </div>
          <div v-if="result.warnings?.length" class="q-mb-sm">
            <q-banner v-for="(w, idx) in result.warnings" :key="`sw-${idx}`" class="bg-amber-1 text-dark q-mb-xs rounded-borders" dense>
              Row {{ w.row }}: {{ w.warning }}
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
import { useAuthStore } from '../stores/auth'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const modeTab = ref('single')
const entities = ref([])
const selectedEntityKey = ref('containers')
const selectedExportKeys = ref([])

const singleFile = ref(null)
const combinedFile = ref(null)
const existingMode = ref('merge')
const replaceMissing = ref(false)
const loadingImport = ref(false)
const result = ref(null)
const createdCredentials = ref([])

const labs = ref([])
const exportLab = ref(null)
const exportStatus = ref(null)
const quantityMode = ref('current')
const loadingExport = ref(false)

const resetScope = ref('inventory_and_logs')
const resetConfirmPhrase = ref('')
const resetPassword = ref('')
const resettingDb = ref(false)
const resetResult = ref(null)

async function executeDatabaseReset() {
  resettingDb.value = true
  resetResult.value = null
  try {
    const { data } = await api.post('/system/database-reset/', {
      scope: resetScope.value,
      confirm_phrase: resetConfirmPhrase.value.trim(),
      password: resetPassword.value
    })
    resetResult.value = data
    resetConfirmPhrase.value = ''
    resetPassword.value = ''
    $q.notify({ type: 'positive', message: `Database reset complete (${data.scope}).` })
    auth.fetchQueueCounts()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Database reset failed') })
  } finally {
    resettingDb.value = false
  }
}

const existingModeOptions = [
  { label: 'Merge by ID / Code (update non-blank cells only; keep QR & codes)', value: 'merge' },
  { label: 'Overwrite matched records (replace all editable fields; keep QR & codes)', value: 'overwrite' },
  { label: 'Skip existing records (insert new rows only)', value: 'skip' },
  { label: 'Error if record already exists', value: 'error' }
]

const sheetPag = ref({ sortBy: 'sheet', descending: false, rowsPerPage: 20 })
const sheetSortOpts = [
  { label: 'Sheet', value: 'sheet' },
  { label: 'Created', value: 'imported_count' },
  { label: 'Updated', value: 'updated_count' },
  { label: 'Errors', value: 'error_count' }
]
const sheetColumns = [
  { name: 'sheet', label: 'Sheet', field: 'sheet', align: 'left', sortable: true },
  { name: 'valid_count', label: 'Valid', field: 'valid_count', align: 'right', sortable: true },
  { name: 'imported_count', label: 'Created', field: 'imported_count', align: 'right', sortable: true },
  { name: 'updated_count', label: 'Updated', field: 'updated_count', align: 'right', sortable: true },
  { name: 'skipped_count', label: 'Skipped', field: 'skipped_count', align: 'right', sortable: true },
  { name: 'removed_count', label: 'Removed/Retired', field: (r) => r.removed_count || 0, align: 'right', sortable: true },
  { name: 'error_count', label: 'Errors', field: 'error_count', align: 'right', sortable: true }
]

const entityOptions = computed(() => entities.value)
const exportableEntities = computed(() => entities.value.filter((e) => e.can_export))
const selectedEntity = computed(() => entities.value.find((e) => e.key === selectedEntityKey.value) || null)

const dynamicPreviewColumns = computed(() => {
  const rows = result.value?.preview || []
  if (!rows.length) return []
  return Object.keys(rows[0]).slice(0, 9).map((k) => ({
    name: k,
    label: k.replace(/_/g, ' '),
    field: (r) => {
      const v = r[k]
      if (v === null || v === undefined || v === '') return '—'
      if (typeof v === 'object') return JSON.stringify(v)
      return String(v)
    },
    align: 'left',
    sortable: true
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
  const url = URL.createObjectURL(new Blob([data]))
  const a = document.createElement('a')
  a.href = url
  a.download = m ? m[1] : fallbackName
  a.click()
  URL.revokeObjectURL(url)
}

async function downloadTemplate(entityKey, fmt) {
  try {
    const resp = await api.get('/data-exchange/template/', { params: { entity: entityKey, output: fmt }, responseType: 'blob' })
    triggerBlobDownload(resp.data, `dmse_${entityKey}_template.${fmt}`, resp.headers)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to download template') })
  }
}

function confirmAndImport(entityKey, fileObj) {
  if (replaceMissing.value && existingMode.value === 'overwrite') {
    $q.dialog({
      title: 'Confirm Replace Entire Table',
      message: 'Records not present in your uploaded file will be deleted (or retired if protected by audit history). Continue?',
      cancel: true,
      ok: { label: 'Replace & Import', color: 'negative' }
    }).onOk(() => runImport(entityKey, fileObj, false))
    return
  }
  runImport(entityKey, fileObj, false)
}

async function runImport(entityKey, fileObj, dryRun) {
  if (!fileObj) return
  loadingImport.value = true
  try {
    const fd = new FormData()
    fd.append('file', fileObj)
    const rm = replaceMissing.value && existingMode.value === 'overwrite'
    const { data } = await api.post(
      `/data-exchange/import/?entity=${entityKey}&dry_run=${dryRun}&existing_mode=${existingMode.value}&replace_missing=${rm}`,
      fd,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    )
    result.value = data
    createdCredentials.value = data.created_credentials || []
    if (!dryRun && !data.error_count) {
      $q.notify({
        type: 'positive',
        message: `Import complete: ${data.imported_count || 0} created, ${data.updated_count || 0} updated, ${data.removed_count || 0} removed/retired.`
      })
    } else if (data.error_count) {
      $q.notify({ type: 'warning', message: `${data.error_count} error(s) found. No changes were committed.` })
    }
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Import failed') })
  } finally {
    loadingImport.value = false
  }
}

async function downloadExport(entitiesParam, output, templateFormat = false) {
  loadingExport.value = true
  try {
    const resp = await api.get('/data-exchange/export/', {
      params: {
        entities: entitiesParam,
        output,
        template_format: templateFormat ? 'true' : 'false',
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
    const [eRes, lRes] = await Promise.all([api.get('/data-exchange/entities/'), api.get('/labs/')])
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
