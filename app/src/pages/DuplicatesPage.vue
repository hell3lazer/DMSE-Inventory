<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">Duplicate Finder & Merge (SysAdmin)</div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          Review potential duplicates across Catalogue Items, Containers, Locations, and Suppliers. Primary SKU, container code, and QR codes are always preserved.
        </div>
      </div>
      <div class="row q-gutter-sm items-center">
        <VisualizerSortBar :options="sortOptions" v-model:sort-by="sortBy" v-model:descending="descending" />
        <q-btn color="primary" icon="refresh" label="Scan Again" :loading="loading" @click="loadDuplicates" />
      </div>
    </div>

    <q-banner v-if="!auth.isSysAdmin" rounded class="bg-red-1 text-negative">
      Only System Administrators can detect and merge duplicate records.
    </q-banner>

    <template v-else>
      <q-tabs v-model="tab" dense align="left" active-color="accent" indicator-color="accent" class="q-mb-md" no-caps>
        <q-tab name="items" :label="`Catalogue Items (${data.items.length})`" />
        <q-tab name="containers" :label="`Containers (${data.containers.length})`" />
        <q-tab name="locations" :label="`Locations (${data.locations.length})`" />
        <q-tab name="suppliers" :label="`Suppliers (${data.suppliers.length})`" />
      </q-tabs>

      <q-inner-loading :showing="loading" />

      <div v-if="!loading && sortedClusters.length === 0" class="dmse-card q-pa-xl text-center">
        <q-icon name="check_circle" color="positive" size="48px" />
        <div class="text-subtitle1 text-weight-bold q-mt-sm">No duplicates found in {{ tab }}</div>
      </div>

      <div v-else class="q-gutter-md">
        <q-card v-for="cl in sortedClusters" :key="cl.key" class="dmse-card q-pa-md">
          <div class="row items-center justify-between q-mb-sm">
            <div>
              <div class="row items-center q-gutter-xs">
                <div class="text-subtitle1 text-weight-bold">{{ cl.reason }}</div>
                <q-badge v-if="cl.match_type" :color="matchBadgeColor(cl.match_type)">
                  {{ cl.match_type.toUpperCase() }}
                  <template v-if="cl.similarity"> · {{ Math.round(cl.similarity * 100) }}%</template>
                </q-badge>
              </div>
              <div class="text-caption" style="color: var(--muted)">
                Select the <strong>primary record to keep</strong>. Its SKU / container code / QR link remain untouched.
              </div>
            </div>
            <div class="row items-center q-gutter-sm">
              <q-checkbox
                v-if="tab === 'containers'"
                v-model="sumQuantities[cl.key]"
                label="Sum remaining stock into primary"
                dense
              />
              <q-btn
                class="dmse-gradient-btn"
                icon="merge_type"
                label="Merge Cluster"
                :loading="mergingKey === cl.key"
                @click="mergeCluster(cl)"
              />
            </div>
          </div>

          <q-list bordered separator class="rounded-borders">
            <q-item v-for="rec in cl.records" :key="rec.id" tag="label" v-ripple>
              <q-item-section avatar>
                <q-radio v-model="primaryByCluster[cl.key]" :val="rec.id" />
              </q-item-section>
              <q-item-section>
                <q-item-label class="text-weight-bold">
                  <template v-if="tab === 'items'">{{ rec.name }} — <code>{{ rec.sku }}</code></template>
                  <template v-else-if="tab === 'containers'">{{ rec.container_code }} — {{ rec.item_name }}</template>
                  <template v-else-if="tab === 'locations'">{{ rec.lab_code }} / {{ rec.code }} — {{ rec.name }}</template>
                  <template v-else>{{ rec.name }} — <code>{{ rec.code }}</code></template>
                  <q-badge v-if="primaryByCluster[cl.key] === rec.id" color="positive" class="q-ml-xs">KEEP PRIMARY</q-badge>
                </q-item-label>
                <q-item-label caption>
                  <template v-if="tab === 'items'">
                    CAS: {{ rec.cas_number || '—' }} · Type: {{ rec.item_type }} · Containers: {{ rec.container_count }} · Equipment: {{ rec.equipment_count }}
                  </template>
                  <template v-else-if="tab === 'containers'">
                    {{ rec.lab_code }} / {{ rec.location_code || 'Unassigned' }} · Lot: {{ rec.lot_number || '—' }} · Balance: {{ Number(rec.current_quantity) }} {{ rec.unit }} · Status: {{ rec.status }} · Logs: {{ rec.usage_count }} · Ledger: {{ rec.ledger_count }}
                  </template>
                  <template v-else-if="tab === 'locations'">
                    Cabinet: {{ rec.cabinet_type_name }} · Cabinet/Row/Col: {{ [rec.cabinet, rec.row, rec.column].filter(Boolean).join('/') || '—' }} · Containers: {{ rec.container_count }}
                  </template>
                  <template v-else>
                    Email: {{ rec.email || '—' }} · Phone: {{ rec.phone || '—' }} · Containers: {{ rec.container_count }}
                  </template>
                </q-item-label>
              </q-item-section>
            </q-item>
          </q-list>
        </q-card>
      </div>
    </template>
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

const tab = ref('items')
const loading = ref(false)
const mergingKey = ref('')
const data = ref({ items: [], containers: [], locations: [], suppliers: [] })
const primaryByCluster = ref({})
const sumQuantities = ref({})

const sortBy = ref('reason')
const descending = ref(false)
const sortOptions = [
  { label: 'Match Reason', value: 'reason' },
  { label: 'Cluster Size', value: 'size' }
]

function matchBadgeColor(t) {
  return { exact: 'negative', cas: 'deep-orange', variant: 'warning', fuzzy: 'secondary' }[t] || 'primary'
}

const sortedClusters = computed(() => {
  const list = [...(data.value[tab.value] || [])]
  list.sort((a, b) => {
    let cmp = 0
    if (sortBy.value === 'size') cmp = a.records.length - b.records.length
    else cmp = a.reason.localeCompare(b.reason)
    return descending.value ? -cmp : cmp
  })
  return list
})

async function loadDuplicates() {
  if (!auth.isSysAdmin) return
  loading.value = true
  try {
    const res = await api.get('/duplicates/')
    data.value = {
      items: res.data.items || [],
      containers: res.data.containers || [],
      locations: res.data.locations || [],
      suppliers: res.data.suppliers || []
    }
    const primaries = {}
    const sums = {}
    for (const k of ['items', 'containers', 'locations', 'suppliers']) {
      for (const cl of data.value[k]) {
        primaries[cl.key] = cl.records[0]?.id
        sums[cl.key] = true
      }
    }
    primaryByCluster.value = primaries
    sumQuantities.value = sums
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    loading.value = false
  }
}

function mergeCluster(cl) {
  const primaryId = primaryByCluster.value[cl.key]
  const dupIds = cl.records.map((r) => r.id).filter((id) => id !== primaryId)
  if (!primaryId || !dupIds.length) return

  $q.dialog({
    title: 'Confirm Duplicate Merge',
    message: `Merge ${dupIds.length} duplicate record(s) into primary ID #${primaryId}? The primary SKU, container code, and QR code will be preserved.`,
    cancel: true,
    ok: { label: 'Merge', color: 'accent' }
  }).onOk(async () => {
    mergingKey.value = cl.key
    try {
      await api.post('/duplicates/merge/', {
        entity_type: tab.value,
        primary_id: primaryId,
        duplicate_ids: dupIds,
        sum_quantities: sumQuantities.value[cl.key] !== false
      })
      $q.notify({ type: 'positive', message: `Merged ${dupIds.length} duplicate(s) cleanly.` })
      loadDuplicates()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    } finally {
      mergingKey.value = ''
    }
  })
}

onMounted(loadDuplicates)
</script>
