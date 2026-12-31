<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="QR Label Studio"
      subtitle="Simplified MATLAB PrintPreview.m A4 Portrait (210 × 297 mm) studio — set rows and columns, auto-fit square QR slots, preview live, and download print-ready PDF."
      v-model:search="search"
      placeholder="Search containers by code, chemical, CAS, or lab…"
      :has-active-filters="Boolean(labFilter || statusFilter)"
      @update:search="loadContainers"
      @clear-filters="clearFilters"
    >
      <template v-slot:actions>
        <q-btn-toggle
          v-model="sourceMode"
          no-caps
          unelevated
          rounded
          toggle-color="primary"
          color="grey-2"
          text-color="dark"
          :options="[
            { label: 'Existing Containers', value: 'existing', icon: 'inventory_2' },
            { label: 'New Blank Batch', value: 'batch', icon: 'add_box' }
          ]"
        />
      </template>

      <template v-slot:filters v-if="sourceMode === 'existing'">
        <q-select
          v-model="statusFilter"
          :options="[
            { label: 'All Statuses', value: null },
            { label: 'Unassigned QR', value: 'unassigned' },
            { label: 'Active', value: 'active' },
            { label: 'Quarantined', value: 'quarantined' }
          ]"
          emit-value map-options dense outlined label="Status"
          class="dmse-flights-pill" style="min-width: 150px"
          @update:model-value="loadContainers"
        />
        <q-select
          v-model="labFilter"
          :options="labOptions"
          option-value="id" option-label="code"
          emit-value map-options clearable dense outlined label="Lab"
          class="dmse-flights-pill" style="min-width: 130px"
          @update:model-value="loadContainers"
        />
        <q-btn outline rounded no-caps dense color="primary" label="Select All" class="q-px-md" :disable="!containers.length" @click="selected = [...containers]" />
        <q-btn v-if="selected.length" flat rounded no-caps dense color="grey-7" :label="`Clear (${selected.length})`" @click="selected = []" />
        <q-btn
          v-if="selected.length && auth.canAdjustOrImport"
          rounded no-caps dense color="negative" icon="delete_sweep"
          :label="`Delete (${selected.length})`" class="q-px-md"
          @click="bulkDeleteOpen = true"
        />
      </template>
    </FlightsFilterConsole>

    <div class="row q-col-gutter-lg">
      <!-- LEFT PANEL: Source Selection -->
      <div class="col-12 col-lg-7">
        <q-card v-if="sourceMode === 'existing'" class="dmse-card" flat style="border-radius: 16px; overflow: hidden">
          <q-card-section class="row items-center justify-between q-py-sm">
            <div class="text-subtitle1 text-weight-bold">
              Containers ({{ containers.length }}) · Selected: {{ selected.length }}
            </div>
            <VisualizerSortBar
              :options="sortOptions"
              v-model:sort-by="pagination.sortBy"
              v-model:descending="pagination.descending"
            />
          </q-card-section>
          <q-separator />
          <q-table
            :rows="containers"
            :columns="columns"
            row-key="id"
            :loading="loading"
            selection="multiple"
            v-model:selected="selected"
            v-model:pagination="pagination"
            flat
          >
            <template v-slot:body-cell-container_code="props">
              <q-td :props="props">
                <router-link :to="`/q/${props.row.container_code}`" class="text-weight-bold text-primary">
                  {{ props.row.container_code }}
                </router-link>
              </q-td>
            </template>
            <template v-slot:body-cell-item_name="props">
              <q-td :props="props">
                <q-badge v-if="props.row.status === 'unassigned'" color="secondary" outline>UNASSIGNED QR</q-badge>
                <span v-else>{{ props.row.item_name }}</span>
              </q-td>
            </template>
            <template v-slot:body-cell-qr="props">
              <q-td :props="props">
                <q-btn flat round dense color="primary" icon="qr_code_2" title="Preview QR" @click="openPreview(props.row)" />
              </q-td>
            </template>
          </q-table>
        </q-card>

        <q-card v-else class="dmse-card q-pa-lg" flat style="border-radius: 16px">
          <div class="text-h6 text-weight-bold q-mb-xs">Generate New Blank QR Batch</div>
          <div class="text-caption q-mb-md" style="color: var(--muted)">
            Reserves unique unassigned container codes in the database (zero collisions, never deletes existing entries). Scan any sticker or import Excel later to link chemicals.
          </div>

          <div class="dmse-schema-section dmse-schema-section-required q-mb-md">
            <div class="dmse-schema-title dmse-schema-title-required">Required *</div>
            <q-input
              v-model.number="batchCount"
              type="number" min="1" max="1000"
              outlined dense
              label="Number of QR Stickers (1–1,000) *"
              :rules="[(v) => (v >= 1 && v <= 1000) || 'Enter 1 to 1,000']"
              hide-bottom-space
            />
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional q-gutter-y-sm">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional</div>
            <q-select
              v-model="batchPrefix"
              :options="[
                { label: 'Chemical prefix (DMSE-CH-XXXXXX)', value: 'DMSE-CH' },
                { label: 'General lab prefix (DMSE-LB-XXXXXX)', value: 'DMSE-LB' }
              ]"
              emit-value map-options dense outlined label="Code Prefix"
            />
            <InlineCreateSelect
              v-model="batchLab"
              entity="lab"
              :options="labOptions"
              option-value="id"
              :option-label="(l) => `${l.code} — ${l.name}`"
              clearable
              label="Pre-Assign Lab (optional)"
              @created="(d) => labOptions.push(d)"
            />
            <q-input v-model="batchNotes" dense outlined label="Batch Note (optional)" />
          </div>
        </q-card>
      </div>

      <!-- RIGHT PANEL: MATLAB PrintPreview.m Dynamic Grid & Live Placeholder A4 Preview -->
      <div class="col-12 col-lg-5">
        <q-card class="dmse-card q-pa-md" flat style="border-radius: 16px; position: sticky; top: 82px">
          <div class="row items-center justify-between q-mb-sm">
            <div class="text-subtitle1 text-weight-bold">A4 Sheet Layout (PrintPreview.m)</div>
            <q-badge color="primary" outline>{{ layoutMetrics.perPage }} / page</q-badge>
          </div>

          <div class="row q-col-gutter-sm q-mb-sm">
            <div class="col-6">
              <q-input v-model.number="cols" type="number" min="1" max="12" outlined dense label="Columns *" />
            </div>
            <div class="col-6">
              <q-input v-model.number="rows" type="number" min="1" max="20" outlined dense label="Rows *" />
            </div>
          </div>

          <q-expansion-item dense icon="tune" label="Margins & Gaps (mm — defaults: 12 / 4)" class="q-mb-sm rounded-borders" style="border: 1px solid var(--border)">
            <div class="row q-col-gutter-xs q-pa-sm">
              <div class="col-6">
                <q-input v-model.number="marginX" type="number" min="2" max="40" step="0.5" outlined dense label="Margin L/R (mm)" />
              </div>
              <div class="col-6">
                <q-input v-model.number="marginY" type="number" min="2" max="40" step="0.5" outlined dense label="Margin T/B (mm)" />
              </div>
              <div class="col-6">
                <q-input v-model.number="gapX" type="number" min="0" max="20" step="0.5" outlined dense label="Gap X (mm)" />
              </div>
              <div class="col-6">
                <q-input v-model.number="gapY" type="number" min="0" max="20" step="0.5" outlined dense label="Gap Y (mm)" />
              </div>
              <div class="col-12">
                <q-checkbox v-model="showGrid" dense label="Show light cut borders in PDF" />
              </div>
            </div>
          </q-expansion-item>

          <!-- Auto-Calculated Dimension Chips -->
          <div class="row q-gutter-xs q-mb-md">
            <q-chip dense square color="indigo-1" text-color="primary" icon="straighten">
              Slot: <strong>{{ layoutMetrics.cellSize.toFixed(1) }} × {{ layoutMetrics.cellSize.toFixed(1) }} mm</strong>
            </q-chip>
            <q-chip dense square color="grey-2" text-color="dark">
              Centered: L/R {{ layoutMetrics.startX.toFixed(1) }} mm · T/B {{ layoutMetrics.startY.toFixed(1) }} mm
            </q-chip>
            <q-chip dense square color="red-1" text-color="accent">
              {{ layoutMetrics.totalPages }} A4 page{{ layoutMetrics.totalPages === 1 ? '' : 's' }} ({{ activeCount }} label{{ activeCount === 1 ? '' : 's' }})
            </q-chip>
          </div>

          <!-- Live Scaled A4 Sheet Preview (210 x 297 mm aspect ratio) with Placeholder QR Codes -->
          <div
            class="bg-white q-mx-auto q-mb-md relative-position"
            style="width: 100%; max-width: 300px; aspect-ratio: 210 / 297; border: 1px solid #cbd5e1; border-radius: 4px; box-shadow: 0 4px 16px rgba(19, 17, 57, 0.12); overflow: hidden"
          >
            <div
              v-for="cell in previewCells"
              :key="cell.index"
              :style="cell.style"
              style="position: absolute; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; box-sizing: border-box"
            >
              <div
                style="font-weight: 800; color: #111827; line-height: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; width: 100%; text-align: center; margin-bottom: 2px"
                :style="{ fontSize: cell.fontSize }"
              >
                {{ cell.label }}
              </div>
              <svg viewBox="0 0 21 21" style="width: 82%; height: auto; aspect-ratio: 1 / 1; display: block">
                <rect width="21" height="21" fill="#ffffff" />
                <rect x="0" y="0" width="7" height="7" fill="#131139" />
                <rect x="1" y="1" width="5" height="5" fill="#ffffff" />
                <rect x="2" y="2" width="3" height="3" fill="#131139" />
                <rect x="14" y="0" width="7" height="7" fill="#131139" />
                <rect x="15" y="1" width="5" height="5" fill="#ffffff" />
                <rect x="16" y="2" width="3" height="3" fill="#131139" />
                <rect x="0" y="14" width="7" height="7" fill="#131139" />
                <rect x="1" y="15" width="5" height="5" fill="#ffffff" />
                <rect x="2" y="16" width="3" height="3" fill="#131139" />
                <rect x="9" y="1" width="2" height="2" fill="#131139" />
                <rect x="10" y="5" width="2" height="2" fill="#131139" />
                <rect x="8" y="8" width="3" height="3" fill="#131139" />
                <rect x="13" y="9" width="2" height="2" fill="#131139" />
                <rect x="17" y="10" width="3" height="2" fill="#131139" />
                <rect x="9" y="14" width="2" height="3" fill="#131139" />
                <rect x="14" y="14" width="3" height="3" fill="#131139" />
                <rect x="18" y="17" width="3" height="4" fill="#131139" />
                <rect x="12" y="18" width="2" height="2" fill="#131139" />
              </svg>
            </div>
          </div>

          <q-btn
            v-if="sourceMode === 'existing'"
            class="full-width dmse-gradient-btn"
            size="md"
            icon="picture_as_pdf"
            :label="`Download PDF (${selected.length} label${selected.length === 1 ? '' : 's'})`"
            :disable="selected.length === 0"
            :loading="downloading"
            @click="downloadSelectedPdf"
          />
          <q-btn
            v-else
            class="full-width dmse-gradient-btn"
            size="md"
            icon="picture_as_pdf"
            :label="`Generate & Download ${batchCount || 0} Blank QR${batchCount === 1 ? '' : 's'}`"
            :disable="!batchCount || batchCount < 1 || batchCount > 1000"
            :loading="generatingBatch"
            @click="preprintBatch"
          />
        </q-card>
      </div>
    </div>

    <QrPreviewDialog v-model="qrDialog" :container="previewContainer" />
    <BulkDeleteDialog
      v-model="bulkDeleteOpen"
      entity="containers"
      entity-label="container(s) / QR sticker(s)"
      :items="selected"
      @deleted="onBulkDeleted"
    />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import FlightsFilterConsole from '../components/FlightsFilterConsole.vue'
import InlineCreateSelect from '../components/InlineCreateSelect.vue'
import QrPreviewDialog from '../components/QrPreviewDialog.vue'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const sourceMode = ref('existing')
const containers = ref([])
const selected = ref([])
const bulkDeleteOpen = ref(false)
const loading = ref(false)
const search = ref('')
const labFilter = ref(null)
const statusFilter = ref(null)
const labOptions = ref([])

// MATLAB PrintPreview.m defaults
const cols = ref(5)
const rows = ref(6)
const marginX = ref(12)
const marginY = ref(12)
const gapX = ref(4)
const gapY = ref(4)
const showGrid = ref(false)

const downloading = ref(false)
const batchCount = ref(30)
const batchPrefix = ref('DMSE-CH')
const batchLab = ref(null)
const batchNotes = ref('')
const generatingBatch = ref(false)

const qrDialog = ref(false)
const previewContainer = ref(null)

const pagination = ref({ sortBy: 'container_code', descending: false, rowsPerPage: 25 })
const sortOptions = [
  { label: 'Container Code', value: 'container_code' },
  { label: 'Chemical / Item', value: 'item_name' },
  { label: 'Lab', value: 'lab_code' },
  { label: 'Status', value: 'status' }
]

const columns = [
  { name: 'container_code', label: 'Code', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical / Status', field: (r) => r.item_name || 'Unassigned', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: (r) => r.lab_code || '—', align: 'left', sortable: true },
  { name: 'qr', label: 'Preview', align: 'center' }
]

const activeCount = computed(() => (sourceMode.value === 'existing' ? selected.value.length : (batchCount.value || 0)))

const layoutMetrics = computed(() => {
  const pageW = 210
  const pageH = 297
  const c = Math.max(1, Math.min(12, Number(cols.value) || 5))
  const r = Math.max(1, Math.min(20, Number(rows.value) || 6))
  const mx = Math.max(2, Math.min(40, Number(marginX.value) || 0))
  const my = Math.max(2, Math.min(40, Number(marginY.value) || 0))
  const gx = Math.max(0, Math.min(20, Number(gapX.value) || 0))
  const gy = Math.max(0, Math.min(20, Number(gapY.value) || 0))
  const maxCellW = (pageW - 2 * mx - (c - 1) * gx) / c
  const maxCellH = (pageH - 2 * my - (r - 1) * gy) / r
  const cellSize = Math.max(8, Math.min(maxCellW, maxCellH))
  const totalGridW = c * cellSize + (c - 1) * gx
  const totalGridH = r * cellSize + (r - 1) * gy
  const startX = (pageW - totalGridW) / 2
  const startY = (pageH - totalGridH) / 2
  const perPage = c * r
  const totalPages = Math.max(1, Math.ceil((activeCount.value || 1) / perPage))
  return { pageW, pageH, cols: c, rows: r, cellSize, gx, gy, startX, startY, perPage, totalPages }
})

const previewCells = computed(() => {
  const m = layoutMetrics.value
  const list = []
  const sampleLabels =
    sourceMode.value === 'existing' && selected.value.length
      ? selected.value.map((x) => x.container_code)
      : []
  for (let r = 0; r < m.rows; r++) {
    for (let c = 0; c < m.cols; c++) {
      const idx = r * m.cols + c
      const leftPct = ((m.startX + c * (m.cellSize + m.gx)) / m.pageW) * 100
      const topPct = ((m.startY + r * (m.cellSize + m.gy)) / m.pageH) * 100
      const wPct = (m.cellSize / m.pageW) * 100
      const hPct = (m.cellSize / m.pageH) * 100
      const filled = activeCount.value === 0 || idx < activeCount.value
      list.push({
        index: idx,
        label: sampleLabels[idx] || `DMSE-CH-${String(idx + 1).padStart(6, '0')}`,
        fontSize: `${Math.max(3.5, Math.min(7.5, m.cellSize * 0.16))}px`,
        style: {
          left: `${leftPct}%`,
          top: `${topPct}%`,
          width: `${wPct}%`,
          height: `${hPct}%`,
          opacity: filled ? 1 : 0.25,
          border: showGrid.value ? '0.5px dashed #cbd5e1' : 'none'
        }
      })
    }
  }
  return list
})

function clearFilters() {
  search.value = ''
  labFilter.value = null
  statusFilter.value = null
  loadContainers()
}

async function loadContainers() {
  loading.value = true
  try {
    containers.value = await fetchAllPages('/containers/', {
      search: search.value || undefined,
      lab: labFilter.value || undefined,
      status: statusFilter.value || undefined
    })
  } finally {
    loading.value = false
  }
}

function onBulkDeleted() {
  selected.value = []
  loadContainers()
}

function openPreview(row) {
  previewContainer.value = row
  qrDialog.value = true
}

function triggerPdf(blobData, filename) {
  const url = URL.createObjectURL(new Blob([blobData], { type: 'application/pdf' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

function layoutPayload() {
  return {
    rows: layoutMetrics.value.rows,
    cols: layoutMetrics.value.cols,
    margin_x_mm: Number(marginX.value),
    margin_y_mm: Number(marginY.value),
    gap_x_mm: Number(gapX.value),
    gap_y_mm: Number(gapY.value),
    show_grid: showGrid.value
  }
}

async function preprintBatch() {
  generatingBatch.value = true
  try {
    const resp = await api.post(
      '/containers/preprint-batch/',
      {
        count: batchCount.value,
        prefix: batchPrefix.value,
        lab: batchLab.value || null,
        notes: batchNotes.value,
        ...layoutPayload()
      },
      { responseType: 'blob' }
    )
    triggerPdf(resp.data, 'dmse_qr_labels.pdf')
    const codes = resp.headers['x-created-codes'] || ''
    $q.notify({
      type: 'positive',
      message: codes
        ? `Generated & downloaded ${batchCount.value} blank QR sticker(s): ${codes.split(',').slice(0, 3).join(', ')}${batchCount.value > 3 ? '…' : ''}`
        : `Generated & downloaded ${batchCount.value} blank QR sticker(s).`
    })
    batchNotes.value = ''
    await loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    generatingBatch.value = false
  }
}

async function downloadSelectedPdf() {
  downloading.value = true
  try {
    const resp = await api.post(
      '/containers/labels/pdf/',
      {
        container_ids: selected.value.map((c) => c.id),
        ...layoutPayload()
      },
      { responseType: 'blob' }
    )
    triggerPdf(resp.data, 'dmse_qr_labels.pdf')
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    downloading.value = false
  }
}

onMounted(async () => {
  loadContainers()
  labOptions.value = await fetchAllPages('/labs/')
})
</script>
