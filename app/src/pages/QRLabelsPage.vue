<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">QR Label Studio</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Pre-print blank unassigned QR stickers or reprint existing bottles. Printed labels strictly contain only the container code centered above the QR code.
        </div>
      </div>
      <div class="row q-gutter-sm items-center">
        <q-select
          v-model="statusFilter"
          :options="[
            { label: 'All Statuses', value: null },
            { label: 'Unassigned QR Only', value: 'unassigned' },
            { label: 'Active Bottles', value: 'active' },
            { label: 'Quarantined', value: 'quarantined' }
          ]"
          emit-value
          map-options
          dense
          outlined
          label="Status"
          style="min-width: 155px"
          @update:model-value="loadContainers"
        />
        <q-select
          v-model="labFilter"
          :options="labOptions"
          option-value="id"
          option-label="code"
          emit-value
          map-options
          clearable
          dense
          outlined
          label="Filter Lab"
          style="min-width: 130px"
          @update:model-value="loadContainers"
        />
        <q-input
          v-model="search"
          dense
          outlined
          clearable
          placeholder="Search code, SKU, chemical..."
          debounce="300"
          @update:model-value="loadContainers"
        />
        <VisualizerSortBar
          :options="sortOptions"
          v-model:sort-by="pagination.sortBy"
          v-model:descending="pagination.descending"
        />
        <q-btn outline color="primary" label="Select All Visible" @click="selectAllVisible" :disable="!containers.length" />
      </div>
    </div>

    <div class="row q-col-gutter-md">
      <div class="col-12 col-lg-8">
        <q-card class="dmse-card">
          <q-card-section class="row items-center justify-between q-pb-sm">
            <div class="text-subtitle1 text-weight-bold">
              Containers & Blank QRs ({{ containers.length }}) · Selected: {{ selected.length }}
            </div>
            <div class="row q-gutter-xs items-center">
              <q-btn
                v-if="selected.length && auth.canAdjustOrImport"
                dense
                color="negative"
                icon="delete_sweep"
                :label="`Delete Selected (${selected.length})`"
                @click="bulkDeleteOpen = true"
              />
              <q-btn v-if="selected.length" flat dense color="grey-7" label="Clear Selection" @click="selected = []" />
            </div>
          </q-card-section>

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
      </div>

      <div class="col-12 col-lg-4 q-gutter-y-md">
        <!-- Pre-Print Blank Unassigned QR Stickers -->
        <q-card class="dmse-card q-pa-md">
          <div class="text-subtitle1 text-weight-bold">Pre-Print Blank QR Stickers</div>
          <div class="text-caption q-mb-sm" style="color: var(--muted)">
            Reserves unique unassigned container codes in the database so stickers never collide. Scan any sticker or import Excel later to link a chemical.
          </div>

          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required</div>
            <q-input
              v-model.number="batchCount"
              type="number"
              min="1"
              max="1000"
              outlined
              dense
              label="Number of QR Stickers (1–1,000) *"
              :rules="[(v) => (v >= 1 && v <= 1000) || 'Enter 1 to 1,000']"
              hide-bottom-space
            />
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional</div>
            <div class="q-gutter-y-sm">
              <q-select
                v-model="batchPrefix"
                :options="[
                  { label: 'Chemical prefix (DMSE-CH-XXXXXX)', value: 'DMSE-CH' },
                  { label: 'General lab prefix (DMSE-LB-XXXXXX)', value: 'DMSE-LB' }
                ]"
                emit-value
                map-options
                dense
                outlined
                label="Code Prefix"
              />
              <q-select
                v-model="batchLab"
                :options="labOptions"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                emit-value
                map-options
                clearable
                dense
                outlined
                label="Pre-Assign Lab (optional)"
              />
              <q-input v-model="batchNotes" dense outlined label="Batch Note (optional)" />
            </div>
          </div>

          <q-btn
            class="full-width dmse-gradient-btn"
            icon="qr_code_2"
            :label="`Generate & Print ${batchCount || 0} Blank QR${batchCount === 1 ? '' : 's'}`"
            :disable="!batchCount || batchCount < 1 || batchCount > 1000"
            :loading="generatingBatch"
            @click="preprintBatch"
          />
        </q-card>

        <!-- Sticker Sheet Layout & Selected Reprint -->
        <q-card class="dmse-card q-pa-md">
          <div class="text-subtitle1 text-weight-bold q-mb-sm">A4 Sticker Sheet Layout</div>
          <q-select
            v-model="preset"
            :options="presetOptions"
            emit-value
            map-options
            dense
            outlined
            label="Label Preset"
            class="q-mb-md"
            @update:model-value="startOffset = 0"
          />

          <div class="text-caption q-mb-xs" style="color: var(--muted)">
            Click the starting slot on your sheet (skips {{ startOffset }} already-used label(s)):
          </div>

          <div
            class="q-pa-sm rounded-borders q-mb-md"
            style="border: 1px solid var(--border); display: grid; gap: 4px"
            :style="{ gridTemplateColumns: `repeat(${gridCols}, 1fr)` }"
          >
            <div
              v-for="slotIdx in totalSlots"
              :key="slotIdx"
              class="cursor-pointer text-center rounded-borders text-weight-medium"
              style="font-size: 10px; padding: 3px 2px"
              :style="slotStyle(slotIdx - 1)"
              @click="startOffset = slotIdx - 1"
            >
              #{{ slotIdx }}
            </div>
          </div>

          <q-btn
            class="full-width"
            color="primary"
            icon="picture_as_pdf"
            :label="`Reprint Selected (${selected.length} label${selected.length === 1 ? '' : 's'})`"
            :disable="selected.length === 0"
            :loading="downloading"
            @click="downloadPdf"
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
import QrPreviewDialog from '../components/QrPreviewDialog.vue'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()
const containers = ref([])
const selected = ref([])
const bulkDeleteOpen = ref(false)
const loading = ref(false)
const search = ref('')
const labFilter = ref(null)
const statusFilter = ref(null)
const labOptions = ref([])

const preset = ref('avery_l7160')
const startOffset = ref(0)
const downloading = ref(false)

const batchCount = ref(10)
const batchPrefix = ref('DMSE-CH')
const batchLab = ref(null)
const batchNotes = ref('')
const generatingBatch = ref(false)

const qrDialog = ref(false)
const previewContainer = ref(null)

const presetOptions = [
  { label: 'Avery L7160 (3 × 7 = 21 labels/sheet)', value: 'avery_l7160' },
  { label: 'High-Density Small (4 × 10 = 40 labels/sheet)', value: 'a4_4x10' },
  { label: 'Mini Stickers (6 × 13 = 78 labels/sheet, 31×21mm)', value: 'a4_6x13' },
  { label: 'Micro Stickers (6 × 16 = 96 labels/sheet, 30×16.5mm)', value: 'a4_6x16' },
  { label: 'Large Bottle Labels (2 × 5 = 10 labels/sheet)', value: 'a4_2x5' }
]

const pagination = ref({ sortBy: 'container_code', descending: false, rowsPerPage: 25 })
const sortOptions = [
  { label: 'Container Code', value: 'container_code' },
  { label: 'Chemical / Item', value: 'item_name' },
  { label: 'Lab', value: 'lab_code' },
  { label: 'Status', value: 'status' },
  { label: 'Expiry Date', value: 'expiry_date' }
]

const gridCols = computed(() => {
  if (preset.value === 'a4_6x13' || preset.value === 'a4_6x16') return 6
  if (preset.value === 'a4_4x10') return 4
  if (preset.value === 'a4_2x5') return 2
  return 3
})
const totalSlots = computed(() => {
  if (preset.value === 'a4_6x16') return 96
  if (preset.value === 'a4_6x13') return 78
  if (preset.value === 'a4_4x10') return 40
  if (preset.value === 'a4_2x5') return 10
  return 21
})

const columns = [
  { name: 'container_code', label: 'Code', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical / Status', field: (r) => r.item_name || 'Unassigned', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab (Optional)', field: (r) => r.lab_code || '—', align: 'left', sortable: true },
  { name: 'expiry_date', label: 'Expiry (Optional)', field: (r) => r.expiry_date || '—', align: 'left', sortable: true },
  { name: 'qr', label: 'Preview', align: 'center' }
]

function slotStyle(idx) {
  const previewCount = selected.value.length > 0 ? selected.value.length : (batchCount.value || 0)
  if (idx < startOffset.value) {
    return { background: 'rgba(148, 163, 184, 0.2)', color: '#94a3b8', border: '1px dashed #cbd5e1' }
  }
  if (idx < startOffset.value + previewCount) {
    return { background: '#131139', color: '#ffffff', border: '1px solid #131139' }
  }
  if (idx === startOffset.value) {
    return { background: 'rgba(227, 66, 52, 0.14)', color: '#e34234', border: '1px solid #e34234' }
  }
  return { border: '1px solid var(--border)' }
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

function selectAllVisible() {
  selected.value = [...containers.value]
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
        preset: preset.value,
        start_offset: startOffset.value
      },
      { responseType: 'blob' }
    )
    triggerPdf(resp.data, 'dmse_blank_qr_labels.pdf')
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

async function downloadPdf() {
  downloading.value = true
  try {
    const resp = await api.post(
      '/containers/labels/pdf/',
      {
        container_ids: selected.value.map((c) => c.id),
        preset: preset.value,
        start_offset: startOffset.value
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
