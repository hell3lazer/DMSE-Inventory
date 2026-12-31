<template>
  <div>
    <!-- Header Omnibox Trigger -->
    <button
      type="button"
      class="dmse-header-omnibox"
      @click="openOmnibox"
      aria-label="Global quick search"
    >
      <q-icon name="search" size="20px" color="accent" />
      <span class="ellipsis text-body2" style="flex: 1; text-align: left">
        Search bottles, chemicals, CAS, or codes…
      </span>
      <span class="dmse-kbd gt-xs">Ctrl+K</span>
    </button>

    <!-- Omnibox Dialog -->
    <q-dialog v-model="open" position="top" transition-show="slide-down" transition-hide="slide-up">
      <q-card class="dmse-card q-mt-lg" style="width: 100%; max-width: 640px; border-radius: 20px">
        <q-card-section class="q-pb-sm">
          <q-input
            ref="inputRef"
            v-model="query"
            autofocus
            outlined
            clearable
            class="dmse-flights-search-input"
            placeholder="Type container code, chemical name, CAS, manufacturer SKU, or equipment tag…"
            debounce="200"
            @update:model-value="runSearch"
            @keydown.enter.prevent="jumpToFirst"
          >
            <template v-slot:prepend>
              <q-icon name="search" color="accent" size="24px" />
            </template>
            <template v-slot:append>
              <q-spinner v-if="loading" color="accent" size="20px" />
            </template>
          </q-input>
        </q-card-section>

        <q-separator />

        <q-card-section class="scroll q-pa-none" style="max-height: 420px">
          <div v-if="!query.trim()" class="q-pa-lg text-center" style="color: var(--muted)">
            <q-icon name="manage_search" size="36px" class="q-mb-xs" />
            <div class="text-body2">Search across <strong>Containers</strong>, <strong>Chemical Catalogue</strong>, and <strong>Equipment</strong>.</div>
          </div>

          <div v-else-if="!loading && !totalMatches" class="q-pa-lg text-center" style="color: var(--muted)">
            No matches found for "<strong>{{ query }}</strong>".
          </div>

          <q-list v-else separator>
            <template v-if="containers.length">
              <q-item-label header class="text-overline text-accent q-pb-none">Containers & QR Stickers</q-item-label>
              <q-item
                v-for="c in containers"
                :key="`c-${c.id}`"
                clickable
                v-ripple
                @click="go(`/q/${c.container_code}`)"
              >
                <q-item-section avatar><q-icon name="science" color="primary" /></q-item-section>
                <q-item-section>
                  <q-item-label class="text-weight-bold">
                    {{ c.container_code }}
                    <span v-if="c.status === 'unassigned'" class="text-secondary">· Unassigned QR</span>
                    <span v-else>· {{ c.item_name }}</span>
                  </q-item-label>
                  <q-item-label caption>
                    {{ c.lab_code || 'No lab' }} {{ c.location_name ? `· ${c.location_name}` : '' }}
                    <span v-if="c.manufacturer_sku"> · Mfr SKU: {{ c.manufacturer_sku }}</span>
                  </q-item-label>
                </q-item-section>
                <q-item-section side>
                  <q-badge :color="c.status === 'active' ? 'positive' : (c.status === 'unassigned' ? 'secondary' : 'grey')">
                    {{ c.status }}
                  </q-badge>
                </q-item-section>
              </q-item>
            </template>

            <template v-if="items.length">
              <q-item-label header class="text-overline text-primary q-pb-none">Chemical Catalogue</q-item-label>
              <q-item
                v-for="it in items"
                :key="`i-${it.id}`"
                clickable
                v-ripple
                @click="go(`/catalogue?search=${encodeURIComponent(it.name)}`)"
              >
                <q-item-section avatar><q-icon name="menu_book" color="secondary" /></q-item-section>
                <q-item-section>
                  <q-item-label class="text-weight-bold">{{ it.name }}</q-item-label>
                  <q-item-label caption>
                    SKU: {{ it.sku }}
                    <span v-if="it.chemical_profile?.cas_number"> · CAS {{ it.chemical_profile.cas_number }}</span>
                  </q-item-label>
                </q-item-section>
                <q-item-section side>
                  <q-badge color="grey-3" text-color="dark">{{ it.item_type }}</q-badge>
                </q-item-section>
              </q-item>
            </template>

            <template v-if="equipment.length">
              <q-item-label header class="text-overline text-secondary q-pb-none">Equipment Assets</q-item-label>
              <q-item
                v-for="eq in equipment"
                :key="`e-${eq.id}`"
                clickable
                v-ripple
                @click="go(`/equipment?search=${encodeURIComponent(eq.asset_tag)}`)"
              >
                <q-item-section avatar><q-icon name="biotech" color="accent" /></q-item-section>
                <q-item-section>
                  <q-item-label class="text-weight-bold">{{ eq.asset_tag }} · {{ eq.item_name }}</q-item-label>
                  <q-item-label caption>{{ eq.lab_code }} · {{ eq.serial_number || 'No serial' }}</q-item-label>
                </q-item-section>
                <q-item-section side>
                  <q-badge color="grey-3" text-color="dark">{{ eq.status }}</q-badge>
                </q-item-section>
              </q-item>
            </template>
          </q-list>
        </q-card-section>
      </q-card>
    </q-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api from '../services/api'

const router = useRouter()
const open = ref(false)
const query = ref('')
const loading = ref(false)
const containers = ref([])
const items = ref([])
const equipment = ref([])
const inputRef = ref(null)

const totalMatches = computed(() => containers.value.length + items.value.length + equipment.value.length)

function openOmnibox() {
  open.value = true
  setTimeout(() => inputRef.value?.focus(), 60)
}

function onKeyDown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    openOmnibox()
  }
}

async function runSearch(val) {
  const q = (val || '').trim()
  if (!q) {
    containers.value = []
    items.value = []
    equipment.value = []
    return
  }
  loading.value = true
  try {
    const [cRes, iRes, eRes] = await Promise.all([
      api.get('/containers/', { params: { search: q, page_size: 8 } }),
      api.get('/items/', { params: { search: q, page_size: 6 } }),
      api.get('/equipment-assets/', { params: { search: q, page_size: 5 } })
    ])
    containers.value = cRes.data.results || cRes.data || []
    items.value = iRes.data.results || iRes.data || []
    equipment.value = eRes.data.results || eRes.data || []
  } catch {
    // ignore transient search errors
  } finally {
    loading.value = false
  }
}

function go(path) {
  open.value = false
  router.push(path)
}

function jumpToFirst() {
  if (containers.value.length) return go(`/q/${containers.value[0].container_code}`)
  if (items.value.length) return go(`/catalogue?search=${encodeURIComponent(items.value[0].name)}`)
  if (equipment.value.length) return go(`/equipment?search=${encodeURIComponent(equipment.value[0].asset_tag)}`)
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeyDown))
</script>
