<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">Department & Lab Oversight</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Live stock metrics, bottle whereabouts, usage activity, and compliance exports.
        </div>
      </div>
      <div class="row q-gutter-sm">
        <q-btn outline color="primary" icon="download" label="Inventory CSV" @click="exportFile('/reports/inventory-export/?output=csv', 'dmse_inventory.csv')" />
        <q-btn outline color="secondary" icon="picture_as_pdf" label="Inventory PDF" @click="exportFile('/reports/inventory-export/?output=pdf', 'dmse_inventory.pdf')" />
        <q-btn outline color="accent" icon="download" label="Usage Logs CSV" @click="exportFile('/reports/usage-export/', 'dmse_usage.csv')" />
      </div>
    </div>

    <div class="row q-col-gutter-md q-mb-md" v-if="kpis">
      <div class="col-6 col-md-4 col-lg-2" v-for="card in kpiCards" :key="card.label">
        <q-card class="dmse-card" flat>
          <q-card-section>
            <div class="row items-center justify-between q-mb-xs">
              <div class="text-caption" style="color: var(--muted)">{{ card.label }}</div>
              <q-icon :name="card.icon" :color="card.iconColor" size="20px" />
            </div>
            <div class="text-h4 text-weight-bold" :class="card.color">{{ card.value }}</div>
          </q-card-section>
        </q-card>
      </div>
    </div>

    <div class="row q-col-gutter-md q-mb-md">
      <div class="col-12 col-md-6">
        <q-card class="dmse-card" flat>
          <q-card-section class="row items-center justify-between q-gutter-sm">
            <div class="text-subtitle1 text-weight-bold">30-Day Usage Activity</div>
            <VisualizerSortBar
              :options="trendSortOpts"
              v-model:sort-by="trendSortBy"
              v-model:descending="trendDesc"
              @change="renderTrendChart"
            />
          </q-card-section>
          <q-card-section class="q-pt-none"><div ref="trendChartEl" style="height: 280px" /></q-card-section>
        </q-card>
      </div>
      <div class="col-12 col-md-6">
        <q-card class="dmse-card" flat>
          <q-card-section class="row items-center justify-between q-gutter-sm">
            <div class="text-subtitle1 text-weight-bold">Lab Metrics Chart</div>
            <VisualizerSortBar
              :options="labChartSortOpts"
              v-model:sort-by="labChartMetric"
              v-model:descending="labChartDesc"
              @change="renderLabChart"
            />
          </q-card-section>
          <q-card-section class="q-pt-none"><div ref="labChartEl" style="height: 280px" /></q-card-section>
        </q-card>
      </div>
    </div>

    <q-card class="dmse-card" flat>
      <q-card-section class="row items-center justify-between q-gutter-sm">
        <div class="text-subtitle1 text-weight-bold">Per-Lab Breakdown</div>
        <VisualizerSortBar
          :options="perLabSortOpts"
          v-model:sort-by="perLabPag.sortBy"
          v-model:descending="perLabPag.descending"
        />
      </q-card-section>
      <q-table
        :rows="perLab"
        :columns="perLabColumns"
        row-key="lab_id"
        v-model:pagination="perLabPag"
        flat
        :grid="$q.screen.lt.md"
      />
    </q-card>
  </q-page>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import * as echarts from 'echarts'
import api from '../services/api'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const kpis = ref(null)
const perLab = ref([])
const dailyTrend = ref([])
const trendChartEl = ref(null)
const labChartEl = ref(null)
let trendChart = null
let labChart = null

const trendSortBy = ref('day')
const trendDesc = ref(false)
const trendSortOpts = [
  { label: 'Date', value: 'day' },
  { label: 'Usage Count', value: 'count' }
]

const labChartMetric = ref('active_containers')
const labChartDesc = ref(true)
const labChartSortOpts = [
  { label: 'Active Bottles', value: 'active_containers' },
  { label: 'Controlled', value: 'controlled_containers' },
  { label: 'Off-Shelf', value: 'active_off_shelf' },
  { label: 'Pending Review', value: 'pending_review_logs' },
  { label: 'Lab Code', value: 'lab_code' }
]

const perLabPag = ref({ sortBy: 'lab_code', descending: false, rowsPerPage: 20 })
const perLabSortOpts = [
  { label: 'Lab Code', value: 'lab_code' },
  { label: 'Lab Name', value: 'lab_name' },
  { label: 'Active Bottles', value: 'active_containers' },
  { label: 'Controlled', value: 'controlled_containers' },
  { label: 'Off-Shelf', value: 'active_off_shelf' },
  { label: 'Pending Review', value: 'pending_review_logs' },
  { label: 'Pending Chemist', value: 'pending_chemist_logs' }
]

const perLabColumns = [
  { name: 'lab_code', label: 'Lab Code', field: 'lab_code', align: 'left', sortable: true },
  { name: 'lab_name', label: 'Lab Name', field: 'lab_name', align: 'left', sortable: true },
  { name: 'active_containers', label: 'Active Bottles', field: 'active_containers', align: 'right', sortable: true },
  { name: 'controlled_containers', label: 'Controlled', field: 'controlled_containers', align: 'right', sortable: true },
  { name: 'active_off_shelf', label: 'Off-Shelf', field: 'active_off_shelf', align: 'right', sortable: true },
  { name: 'pending_review_logs', label: 'Pending Review', field: 'pending_review_logs', align: 'right', sortable: true },
  { name: 'pending_chemist_logs', label: 'Pending Chemist', field: 'pending_chemist_logs', align: 'right', sortable: true }
]

const kpiCards = computed(() => {
  if (!kpis.value) return []
  return [
    { label: 'Active Bottles', value: kpis.value.active_containers, color: 'text-primary', icon: 'science', iconColor: 'primary' },
    { label: 'Off-Shelf Now', value: kpis.value.active_off_shelf_count ?? 0, color: 'text-warning', icon: 'outbox', iconColor: 'warning' },
    { label: 'Overdue Returns', value: kpis.value.overdue_off_shelf_count ?? 0, color: 'text-negative', icon: 'schedule', iconColor: 'negative' },
    { label: 'Controlled', value: kpis.value.controlled_containers, color: 'text-deep-orange', icon: 'verified_user', iconColor: 'deep-orange' },
    { label: 'Pending Chemist', value: kpis.value.pending_chemist_count, color: 'text-amber-9', icon: 'pending_actions', iconColor: 'amber-9' },
    { label: 'Expiring ≤90d', value: kpis.value.expiring_90d_count, color: 'text-negative', icon: 'event_busy', iconColor: 'negative' }
  ]
})

function renderTrendChart() {
  if (!trendChartEl.value) return
  if (!trendChart) trendChart = echarts.init(trendChartEl.value)
  const rows = [...dailyTrend.value].sort((a, b) => {
    const cmp = trendSortBy.value === 'count' ? a.count - b.count : String(a.day).localeCompare(String(b.day))
    return trendDesc.value ? -cmp : cmp
  })
  trendChart.setOption({
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: rows.map((d) => d.day) },
    yAxis: { type: 'value', minInterval: 1 },
    series: [{ type: 'line', smooth: true, itemStyle: { color: '#131139' }, areaStyle: { color: 'rgba(19,17,57,0.08)' }, data: rows.map((d) => d.count) }]
  })
}

function renderLabChart() {
  if (!labChartEl.value) return
  if (!labChart) labChart = echarts.init(labChartEl.value)
  const field = labChartMetric.value
  const rows = [...perLab.value].sort((a, b) => {
    const cmp = field === 'lab_code' ? String(a.lab_code).localeCompare(String(b.lab_code)) : (Number(a[field] || 0) - Number(b[field] || 0))
    return labChartDesc.value ? -cmp : cmp
  })
  const plotField = field === 'lab_code' ? 'active_containers' : field
  labChart.setOption({
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: rows.map((l) => l.lab_code) },
    yAxis: { type: 'value', minInterval: 1 },
    series: [{ type: 'bar', itemStyle: { color: '#e34234', borderRadius: [6, 6, 0, 0] }, data: rows.map((l) => l[plotField] || 0) }]
  })
}

async function exportFile(url, filename) {
  const resp = await api.get(url, { responseType: 'blob' })
  const blobUrl = URL.createObjectURL(new Blob([resp.data]))
  const a = document.createElement('a')
  a.href = blobUrl
  a.download = filename
  a.click()
  URL.revokeObjectURL(blobUrl)
}

onMounted(async () => {
  const { data } = await api.get('/reports/overview/')
  kpis.value = data.kpis
  perLab.value = data.per_lab
  dailyTrend.value = data.daily_usage_trend
  await nextTick()
  renderTrendChart()
  renderLabChart()
})

onBeforeUnmount(() => {
  trendChart?.dispose()
  labChart?.dispose()
})
</script>
