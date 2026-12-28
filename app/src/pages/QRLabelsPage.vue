<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">QR Label Studio</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Preview bottle QR codes (bound to container code), choose a sticker sheet start slot, and download print-ready A4 PDFs.
        </div>
      </div>
      <div class="row q-gutter-sm items-center">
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
          style="min-width: 140px"
          @update:model-value="loadContainers"
        />
        <q-input
          v-model="search"
          dense
          outlined
          clearable
          placeholder="Search bottle, chemical..."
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
              Bottles ({{ containers.length }}) · Selected: {{ selected.length }}
            </div>
            <q-btn v-if="selected.length" flat dense color="grey-7" label="Clear Selection" @click="selected = []" />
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
                <span class="text-weight-bold text-primary">{{ props.row.container_code }}</span>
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

      <div class="col-12 col-lg-4">
        <q-card class="dmse-card q-pa-md">
          <div class="text-subtitle1 text-weight-bold q-mb-sm">A4 Sticker Sheet Layout</div>
          <q-select
            v-model="preset"
            :options="[
              { label: 'Avery L7160 (3 × 7 = 21 labels/sheet)', value: 'avery_l7160' },
              { label: 'Large Bottle Labels (2 × 5 = 10 labels/sheet)', value: 'a4_2x5' }
            ]"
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
            style="border: 1px solid var(--border); display: grid; gap: 6px"
            :style="{ gridTemplateColumns: `repeat(${gridCols}, 1fr)` }"
          >
            <div
              v-for="slotIdx in totalSlots"
              :key="slotIdx"
              class="cursor-pointer text-center q-pa-xs rounded-borders text-caption text-weight-medium"
              :style="slotStyle(slotIdx - 1)"
              @click="startOffset = slotIdx - 1"
            >
              #{{ slotIdx }}
            </div>
          </div>

          <q-btn
            class="full-width dmse-gradient-btn"
            icon="picture_as_pdf"
            :label="`Download PDF (${selected.length} label${selected.length === 1 ? '' : 's'})`"
            :disable="selected.length === 0"
            :loading="downloading"
            @click="downloadPdf"
          />
        </q-card>
      </div>
    </div>

    <QrPreviewDialog v-model="qrDialog" :container="previewContainer" />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import QrPreviewDialog from '../components/QrPreviewDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const $q = useQuasar()
const containers = ref([])
const selected = ref([])
const loading = ref(false)
const search = ref('')
const labFilter = ref(null)
const labOptions = ref([])

const preset = ref('avery_l7160')
const startOffset = ref(0)
const downloading = ref(false)

const qrDialog = ref(false)
const previewContainer = ref(null)

const pagination = ref({ sortBy: 'container_code', descending: false, rowsPerPage: 15 })
const sortOptions = [
  { label: 'Container Code', value: 'container_code' },
  { label: 'Chemical / Item', value: 'item_name' },
  { label: 'Lab', value: 'lab_code' },
  { label: 'Expiry Date', value: 'expiry_date' }
]

const gridCols = computed(() => (preset.value === 'avery_l7160' ? 3 : 2))
const totalSlots = computed(() => (preset.value === 'avery_l7160' ? 21 : 10))

const columns = [
  { name: 'container_code', label: 'Code', field: 'container_code', align: 'left', sortable: true },
  { name: 'item_name', label: 'Chemical / Item', field: 'item_name', align: 'left', sortable: true },
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'expiry_date', label: 'Expiry', field: (r) => r.expiry_date || '—', align: 'left', sortable: true },
  { name: 'qr', label: 'Preview', align: 'center' }
]

function slotStyle(idx) {
  if (idx < startOffset.value) {
    return { background: 'rgba(148, 163, 184, 0.2)', color: '#94a3b8', border: '1px dashed #cbd5e1' }
  }
  if (idx < startOffset.value + selected.value.length) {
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
    const { data } = await api.get('/containers/', {
      params: { search: search.value || undefined, lab: labFilter.value || undefined, page_size: 200 }
    })
    containers.value = data.results || data
  } finally {
    loading.value = false
  }
}

function selectAllVisible() {
  selected.value = [...containers.value]
}

function openPreview(row) {
  previewContainer.value = row
  qrDialog.value = true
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
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'dmse_qr_labels.pdf'
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    downloading.value = false
  }
}

onMounted(async () => {
  loadContainers()
  const { data } = await api.get('/labs/')
  labOptions.value = data.results || data
})
</script>
