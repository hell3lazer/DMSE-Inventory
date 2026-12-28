<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Department & Lab Oversight</div>
        <div class="text-caption text-grey-6">Live stock metrics, bottle whereabouts, usage activity, and compliance exports.</div>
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
              <div class="text-caption text-grey-6">{{ card.label }}</div>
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
          <q-card-section class="text-subtitle1 text-weight-bold">30-Day Usage Activity</q-card-section>
          <q-card-section><div ref="trendChartEl" style="height: 280px" /></q-card-section>
        </q-card>
      </div>
      <div class="col-12 col-md-6">
        <q-card class="dmse-card" flat>
          <q-card-section class="text-subtitle1 text-weight-bold">Active Bottles by Lab</q-card-section>
          <q-card-section><div ref="labChartEl" style="height: 280px" /></q-card-section>
        </q-card>
      </div>
    </div>

    <q-card class="dmse-card" flat>
      <q-card-section class="text-subtitle1 text-weight-bold">Per-Lab Breakdown</q-card-section>
      <q-table :rows="perLab" :columns="perLabColumns" row-key="lab_id" flat :grid="$q.screen.lt.md" />
    </q-card>
  </q-page>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import * as echarts from 'echarts'
import api from '../services/api'

const kpis = ref(null)
const perLab = ref([])
const trendChartEl = ref(null)
const labChartEl = ref(null)

const perLabColumns = [
  { name: 'lab_code', label: 'Lab Code', field: 'lab_code', align: 'left', sortable: true },
  { name: 'lab_name', label: 'Lab Name', field: 'lab_name', align: 'left' },
  { name: 'active_containers', label: 'Active Bottles', field: 'active_containers', align: 'right' },
  { name: 'controlled_containers', label: 'Controlled', field: 'controlled_containers', align: 'right' },
  { name: 'active_off_shelf', label: 'Off-Shelf', field: 'active_off_shelf', align: 'right' },
  { name: 'pending_review_logs', label: 'Pending Review', field: 'pending_review_logs', align: 'right' },
  { name: 'pending_chemist_logs', label: 'Pending Chemist', field: 'pending_chemist_logs', align: 'right' }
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
  await nextTick()

  if (trendChartEl.value) {
    const c1 = echarts.init(trendChartEl.value)
    c1.setOption({
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: data.daily_usage_trend.map((d) => d.day) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [{ type: 'line', smooth: true, itemStyle: { color: '#4f46e5' }, data: data.daily_usage_trend.map((d) => d.count) }]
    })
  }
  if (labChartEl.value) {
    const c2 = echarts.init(labChartEl.value)
    c2.setOption({
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: data.per_lab.map((l) => l.lab_code) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [{ type: 'bar', itemStyle: { color: '#0ea5e9', borderRadius: [6, 6, 0, 0] }, data: data.per_lab.map((l) => l.active_containers) }]
    })
  }
})
</script>
