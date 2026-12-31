<template>
  <q-page class="q-pa-md">
    <div class="row justify-center">
      <div class="col-12 col-md-9 col-lg-7">
        <q-inner-loading :showing="loading" />

        <q-banner v-if="errorMsg" class="bg-negative text-white q-mb-md rounded-borders">
          {{ errorMsg }}
          <template v-slot:action>
            <q-btn flat color="white" label="Back to Scan" to="/scan" />
          </template>
        </q-banner>

        <template v-if="bottle">
          <q-banner v-if="auth.isGuest" rounded class="bg-blue-1 text-primary q-mb-md">
            <template v-slot:avatar><q-icon name="visibility" /></template>
            Viewing in <strong>Guest Read-Only</strong> mode. Sign in to log chemical consumption or checkouts.
          </q-banner>
          <!-- Unassigned Pre-Printed QR Card -->
          <q-card v-if="bottle.status === 'unassigned'" class="dmse-card q-mb-md">
            <q-card-section>
              <div class="row items-center justify-between q-mb-xs">
                <div>
                  <div class="text-overline text-secondary">PRE-PRINTED QR STICKER</div>
                  <div class="text-h5 text-weight-bold text-primary">{{ bottle.container_code }}</div>
                </div>
                <q-chip color="secondary" text-color="white" class="text-uppercase">Unassigned</q-chip>
              </div>
              <div class="text-body2" style="color: var(--muted)">
                This QR code is reserved in the database but is not yet linked to a chemical or bottle.
              </div>
            </q-card-section>

            <q-separator />

            <q-card-section v-if="auth.canReviewLogs">
              <div class="text-subtitle1 text-weight-bold q-mb-sm">Link Chemical to This Bottle</div>
              <q-form @submit.prevent="submitAssignBottle">
                <div class="dmse-schema-section dmse-schema-section-required">
                  <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
                  <div class="q-gutter-y-sm">
                    <InlineCreateSelect
                      v-model="assignForm.item"
                      entity="item"
                      :options="items"
                      option-value="id"
                      option-label="name"
                      label="Chemical / Item *"
                      @created="(it) => items.unshift(it)"
                    />
                    <InlineCreateSelect
                      v-model="assignForm.lab"
                      entity="lab"
                      :options="labs"
                      option-value="id"
                      :option-label="(l) => `${l.code} — ${l.name}`"
                      label="Lab *"
                      @created="(l) => labs.push(l)"
                    />
                    <div class="row q-col-gutter-sm">
                      <q-input v-model="assignForm.initial_quantity" type="number" step="any" min="0.0001" outlined dense label="Initial Quantity *" class="col-7" required />
                      <InlineCreateSelect
                        v-model="assignForm.unit"
                        entity="unit"
                        :options="unitOptions"
                        label="Unit *"
                        class="col-5"
                        @created="(u) => { if (!unitOptions.includes(u)) unitOptions.push(u) }"
                      />
                    </div>
                  </div>
                </div>

                <div class="dmse-schema-section dmse-schema-section-optional">
                  <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
                  <div class="q-gutter-y-sm">
                    <InlineCreateSelect
                      v-model="assignForm.location"
                      entity="location"
                      :options="locationsForAssignLab"
                      :default-lab-id="assignForm.lab"
                      :labs="labs"
                      :cabinet-types="cabinetTypes"
                      option-value="id"
                      :option-label="(l) => `${l.name} (${[l.cabinet, l.row, l.column].filter(Boolean).join('/') || l.code})`"
                      label="Storage Location"
                      clearable
                      @created="(loc) => locations.push(loc)"
                    />
                    <div class="row q-col-gutter-sm">
                      <q-input v-model="assignForm.lot_number" outlined dense label="Lot Number" class="col-6" />
                      <q-input v-model="assignForm.manufacturer_sku" outlined dense label="Manufacturer SKU" class="col-6" />
                    </div>
                    <q-input v-model="assignForm.expiry_date" type="date" outlined dense stack-label label="Expiry Date" />
                    <q-input v-model="assignForm.notes" type="textarea" rows="2" outlined dense label="Notes" />
                  </div>
                </div>

                <q-btn type="submit" class="dmse-gradient-btn full-width q-mt-sm" icon="link" label="Link & Activate Bottle" :loading="assigning" />
              </q-form>
            </q-card-section>

            <q-card-section v-else>
              <q-banner rounded class="bg-blue-1 text-primary">
                <template v-slot:avatar><q-icon name="info" /></template>
                Please ask lab staff or a Chemist to assign a chemical to <strong>{{ bottle.container_code }}</strong> before logging consumption.
              </q-banner>
            </q-card-section>
          </q-card>

          <template v-else>
          <q-banner v-if="bottle.status === 'quarantined' || bottle.status === 'disposed'" class="bg-negative text-white q-mb-md rounded-borders">
            This container is marked <strong>{{ bottle.status.toUpperCase() }}</strong> and cannot be used or removed.
          </q-banner>
          <q-banner v-else-if="bottle.is_expired" class="bg-warning text-black q-mb-md rounded-borders">
            <strong>Warning:</strong> This container expired on {{ bottle.expiry_date }}. Verify with lab staff before use.
          </q-banner>
          <q-banner v-if="bottle.chemical_profile?.is_controlled" class="bg-deep-orange-8 text-white q-mb-md rounded-borders">
            <strong>Controlled Substance</strong> ({{ bottle.chemical_profile.regulation_category || 'Regulated' }}):
            Usage and off-shelf removals require <strong>Chemist confirmation</strong> before dispensing.
          </q-banner>

          <!-- Live Off-Shelf / Out-of-Lab Whereabouts Banner -->
          <q-card v-if="bottle.active_checkout" class="dmse-card q-mb-md bg-amber-1 text-dark">
            <q-card-section>
              <div class="row items-start justify-between q-gutter-sm">
                <div>
                  <div class="row items-center q-gutter-xs text-weight-bold text-amber-10">
                    <q-icon name="outbox" size="20px" />
                    <span>
                      {{ bottle.active_checkout.removal_scope === 'out_of_lab' ? 'OUT OF HOME LAB' : 'OFF-SHELF (IN LAB)' }}
                    </span>
                    <q-badge v-if="bottle.active_checkout.is_overdue" color="negative">OVERDUE</q-badge>
                  </div>
                  <div v-if="!auth.isGuest && bottle.active_checkout.username !== 'redacted'" class="text-body2 q-mt-xs">
                    Held by <strong>{{ bottle.active_checkout.user_full_name }}</strong>
                    ({{ bottle.active_checkout.username }})
                  </div>
                  <div v-else class="text-body2 q-mt-xs">
                    Currently checked out of storage
                  </div>
                  <div class="text-body2">
                    Location: <strong>{{ bottle.active_checkout.destination_room }}</strong> ·
                    Keeping spot: <strong>{{ bottle.active_checkout.keeping_spot }}</strong>
                  </div>
                  <div class="text-caption text-grey-8 q-mt-xs">
                    Expected return: {{ formatDateTime(bottle.active_checkout.expected_return_at) }}
                    <span v-if="!auth.isGuest && bottle.active_checkout.supervisor_name"> · Supervisor: {{ bottle.active_checkout.supervisor_name }}</span>
                  </div>
                </div>
              </div>

              <q-separator class="q-my-sm" v-if="canReturnActiveCheckout" />

              <q-form v-if="canReturnActiveCheckout" @submit.prevent="submitReturn" class="q-gutter-sm q-mt-sm">
                <div class="text-subtitle2 text-weight-bold">Return Bottle to Shelf</div>
                <div class="row q-col-gutter-sm">
                  <div class="col-7">
                    <q-input
                      v-model="returnForm.consumed_amount"
                      type="number"
                      step="any"
                      min="0"
                      outlined
                      dense
                      bg-color="white"
                      label="Amount Used While Out (optional)"
                    />
                  </div>
                  <div class="col-5">
                    <q-select
                      v-model="returnForm.consumed_unit"
                      :options="unitOptions"
                      outlined
                      dense
                      bg-color="white"
                      label="Unit"
                    />
                  </div>
                </div>
                <q-input
                  v-model="returnForm.return_notes"
                  outlined
                  dense
                  bg-color="white"
                  label="Return Notes (condition / shelf check)"
                />
                <q-btn
                  type="submit"
                  color="positive"
                  icon="assignment_return"
                  label="Confirm Return to Shelf"
                  :loading="returning"
                />
              </q-form>
            </q-card-section>
          </q-card>

          <!-- Main Bottle Summary Card -->
          <q-card class="dmse-card q-mb-md">
            <q-card-section>
              <div class="row items-start justify-between q-col-gutter-sm">
                <div class="col">
                  <div class="text-overline text-primary">{{ bottle.container_code }}</div>
                  <div class="text-h5 text-weight-bold">{{ bottle.item_name }}</div>
                  <div class="text-subtitle2 text-grey-6" v-if="bottle.chemical_profile">
                    {{ bottle.chemical_profile.formula || 'No formula' }}
                    <span v-if="bottle.chemical_profile.cas_number"> · CAS {{ bottle.chemical_profile.cas_number }}</span>
                  </div>
                </div>
                <div class="col-auto row items-center q-gutter-xs">
                  <q-btn outline round dense color="primary" icon="qr_code_2" title="Show Bottle QR" @click="qrDialog = true" />
                  <q-chip :color="statusColor(bottle.status)" text-color="white" class="text-uppercase">
                    {{ bottle.status }}
                  </q-chip>
                </div>
              </div>

              <div class="q-mt-sm q-gutter-xs" v-if="bottle.chemical_profile">
                <q-chip
                  v-if="bottle.chemical_profile.signal_word && bottle.chemical_profile.signal_word !== 'None'"
                  color="red-8"
                  text-color="white"
                  dense
                >
                  {{ bottle.chemical_profile.signal_word }}
                </q-chip>
                <q-chip
                  v-for="ghs in bottle.chemical_profile.ghs_pictograms || []"
                  :key="ghs"
                  color="amber-9"
                  text-color="white"
                  dense
                  icon="warning"
                >
                  {{ ghs }}
                </q-chip>
              </div>
            </q-card-section>

            <q-separator />

            <q-card-section class="row q-col-gutter-md">
              <div class="col-12">
                <div class="row justify-between text-caption text-grey-6 q-mb-xs">
                  <span>Stock Balance</span>
                  <span>
                    <strong>{{ Number(bottle.current_quantity) }}</strong> / {{ Number(bottle.initial_quantity) }} {{ bottle.unit }}
                  </span>
                </div>
                <q-linear-progress :value="stockRatio" rounded size="10px" :color="stockRatio < 0.2 ? 'negative' : 'primary'" />
              </div>

              <div class="col-6">
                <div class="text-caption text-grey-6">Home Lab & Location</div>
                <div class="text-body1 text-weight-medium">{{ bottle.lab_code }} — {{ bottle.location_name || 'Unassigned' }}</div>
                <div v-if="bottle.location_cabinet || bottle.location_row || bottle.location_column" class="text-caption text-grey-7">
                  Cab {{ bottle.location_cabinet || '—' }} / Row {{ bottle.location_row || '—' }} / Col {{ bottle.location_column || '—' }}
                </div>
              </div>
              <div class="col-6">
                <div class="text-caption text-grey-6">Expiry & Lot</div>
                <div class="text-body2">{{ bottle.expiry_date || 'No expiry' }} · Lot {{ bottle.lot_number || 'N/A' }}</div>
              </div>
              <div class="col-12" v-if="bottle.manufacturer_sku">
                <div class="text-caption text-grey-6">Manufacturer SKU</div>
                <div class="text-body2"><code>{{ bottle.manufacturer_sku }}</code></div>
              </div>
              <div class="col-12" v-if="bottle.chemical_profile?.safety_notes">
                <div class="text-caption text-grey-6">Safety Notes</div>
                <div class="text-body2">{{ bottle.chemical_profile.safety_notes }}</div>
              </div>
              <div class="col-12" v-if="sdsLink">
                <q-btn outline color="primary" icon="description" label="View SDS" :href="sdsLink" target="_blank" size="sm" />
              </div>
            </q-card-section>
          </q-card>

          <!-- Action Card: Consume In-Place OR Take Off-Shelf / Out of Lab -->
          <q-card v-if="auth.canSubmitUsage && bottle.status === 'active'" class="dmse-card">
            <q-card-section class="q-pb-none">
              <q-btn-toggle
                v-model="actionMode"
                spread
                no-caps
                unelevated
                toggle-color="primary"
                color="grey-2"
                text-color="dark"
                :options="[
                  { label: 'Consume In-Place', value: 'consume', icon: 'science' },
                  {
                    label: 'Take Off-Shelf / Out of Lab',
                    value: 'checkout',
                    icon: 'outbox',
                    disable: Boolean(bottle.active_checkout)
                  }
                ]"
              />
            </q-card-section>

            <!-- Mode 1: Consume In-Place -->
            <q-card-section v-if="actionMode === 'consume'">
              <div class="text-caption text-grey-6 q-mb-md">
                {{
                  bottle.chemical_profile?.is_controlled
                    ? 'Saves as pending Chemist confirmation (no immediate deduction).'
                    : 'Deducts stock immediately; lab staff will review afterwards.'
                }}
              </div>

              <q-form @submit.prevent="submitUsage" class="q-gutter-md">
                <div class="row q-col-gutter-sm">
                  <div class="col-7">
                    <q-input v-model="amount" type="number" step="any" min="0.0001" outlined dense label="Amount Used" required />
                  </div>
                  <div class="col-5">
                    <q-select v-model="unit" :options="unitOptions" outlined dense label="Unit" required />
                  </div>
                </div>
                <q-input v-model="purpose" outlined dense label="Experiment / Purpose" required />
                <q-input v-model="notes" outlined dense type="textarea" rows="2" label="Notes (optional)" />

                <q-btn
                  type="submit"
                  color="primary"
                  class="full-width"
                  :label="bottle.chemical_profile?.is_controlled ? 'Submit for Chemist Confirmation' : 'Submit Usage Log'"
                  :loading="submitting"
                />
              </q-form>
            </q-card-section>

            <!-- Mode 2: Take Off-Shelf / Out of Lab -->
            <q-card-section v-else>
              <div class="text-caption text-grey-6 q-mb-md">
                {{
                  bottle.chemical_profile?.is_controlled
                    ? 'Controlled bottle removal requires Chemist confirmation before taking the bottle.'
                    : 'Records live bottle whereabouts immediately so lab staff know where the container is kept.'
                }}
              </div>

              <q-form @submit.prevent="submitCheckout" class="q-gutter-md">
                <q-btn-toggle
                  v-model="checkoutForm.removal_scope"
                  spread
                  no-caps
                  unelevated
                  toggle-color="secondary"
                  color="grey-2"
                  text-color="dark"
                  :options="[
                    { label: 'Off-Shelf (Within Home Lab)', value: 'within_lab' },
                    { label: 'Out of Lab (Another Room / Lab)', value: 'out_of_lab' }
                  ]"
                />

                <q-select
                  v-if="checkoutForm.removal_scope === 'out_of_lab'"
                  v-model="checkoutForm.destination_lab"
                  :options="labs"
                  option-value="id"
                  :option-label="(l) => `${l.code} - ${l.name}`"
                  emit-value
                  map-options
                  outlined
                  dense
                  clearable
                  label="Destination Registered Lab (optional)"
                />

                <q-input
                  v-model="checkoutForm.destination_room"
                  outlined
                  dense
                  label="Destination Lab / Room / Building *"
                  placeholder="e.g., Polymer Lab B204 or Synthesis Bench Area"
                  required
                />

                <q-input
                  v-model="checkoutForm.keeping_spot"
                  outlined
                  dense
                  label="Specific Keeping Spot / Storage Condition *"
                  placeholder="e.g., Fume Hood 2, Bench 4, 4°C Fridge, Desiccator"
                  required
                />

                <q-input
                  v-if="checkoutForm.removal_scope === 'out_of_lab'"
                  v-model="checkoutForm.supervisor_name"
                  outlined
                  dense
                  label="Supervisor / Academic Staff Name *"
                  placeholder="Required when taking bottle out of home lab"
                  required
                />

                <q-input
                  v-model="checkoutForm.expected_return_at"
                  type="datetime-local"
                  outlined
                  dense
                  stack-label
                  label="Expected Return Date & Time *"
                  required
                />

                <q-input
                  v-model="checkoutForm.purpose"
                  outlined
                  dense
                  label="Experiment / Purpose *"
                  required
                />

                <div class="row q-col-gutter-sm">
                  <div class="col-7">
                    <q-input
                      v-model="checkoutForm.upfront_amount"
                      type="number"
                      step="any"
                      min="0"
                      outlined
                      dense
                      label="Upfront Consumption (optional)"
                    />
                  </div>
                  <div class="col-5">
                    <q-select
                      v-model="checkoutForm.upfront_unit"
                      :options="unitOptions"
                      outlined
                      dense
                      label="Unit"
                    />
                  </div>
                </div>

                <q-btn
                  type="submit"
                  color="primary"
                  icon="outbox"
                  class="full-width"
                  :label="bottle.chemical_profile?.is_controlled ? 'Request Chemist Approval for Removal' : 'Log Off-Shelf / Out-of-Lab Removal'"
                  :loading="submittingCheckout"
                />
              </q-form>
            </q-card-section>
          </q-card>
          </template>
        </template>
      </div>
    </div>

    <QrPreviewDialog v-model="qrDialog" :container="bottle" />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import InlineCreateSelect from '../components/InlineCreateSelect.vue'
import QrPreviewDialog from '../components/QrPreviewDialog.vue'

const route = useRoute()
const router = useRouter()
const $q = useQuasar()
const auth = useAuthStore()

const bottle = ref(null)
const labs = ref([])
const items = ref([])
const locations = ref([])
const cabinetTypes = ref([])
const loading = ref(true)
const errorMsg = ref('')
const qrDialog = ref(false)
const actionMode = ref('consume')
const assigning = ref(false)
const assignForm = ref({
  item: null,
  lab: null,
  location: null,
  initial_quantity: '',
  unit: 'mL',
  lot_number: '',
  manufacturer_sku: '',
  expiry_date: '',
  notes: ''
})

const locationsForAssignLab = computed(() => locations.value.filter((l) => !assignForm.value.lab || l.lab === assignForm.value.lab))

const amount = ref('')
const unit = ref('mL')
const purpose = ref('')
const notes = ref('')
const submitting = ref(false)
let clientUuid = crypto.randomUUID ? crypto.randomUUID() : String(Date.now())

const defaultReturnDateTime = () => {
  const d = new Date(Date.now() + 4 * 3600 * 1000)
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset())
  return d.toISOString().slice(0, 16)
}

const checkoutForm = ref({
  removal_scope: 'within_lab',
  destination_lab: null,
  destination_room: '',
  keeping_spot: '',
  supervisor_name: '',
  expected_return_at: defaultReturnDateTime(),
  purpose: '',
  upfront_amount: '',
  upfront_unit: 'mL'
})
const submittingCheckout = ref(false)

const returnForm = ref({
  consumed_amount: '',
  consumed_unit: 'mL',
  return_notes: ''
})
const returning = ref(false)

const unitOptions = ref(['mL', 'L', 'uL', 'g', 'mg', 'kg', 'pcs', 'units'])

const sdsLink = computed(() => {
  const p = bottle.value?.chemical_profile
  if (!p) return ''
  return p.sds_file || p.sds_url || ''
})

const stockRatio = computed(() => {
  if (!bottle.value || !Number(bottle.value.initial_quantity)) return 0
  return Math.min(1, Math.max(0, Number(bottle.value.current_quantity) / Number(bottle.value.initial_quantity)))
})

const canReturnActiveCheckout = computed(() => {
  if (auth.isGuest) return false
  const ac = bottle.value?.active_checkout
  if (!ac) return false
  return ac.user === auth.user?.id || auth.canReviewLogs
})

function statusColor(st) {
  return { unassigned: 'secondary', active: 'positive', empty: 'grey-7', quarantined: 'warning', disposed: 'negative' }[st] || 'primary'
}

function formatDateTime(iso) {
  if (!iso) return '—'
  return iso.slice(0, 16).replace('T', ' ')
}

async function loadBottle() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [bRes, lRes] = await Promise.all([
      api.get(`/containers/resolve/${route.params.token}/`),
      api.get('/labs/')
    ])
    bottle.value = bRes.data
    labs.value = lRes.data.results || lRes.data
    if (bRes.data.status === 'unassigned') {
      assignForm.value.lab = bRes.data.lab || null
      if (auth.canReviewLogs) {
        const [itemsData, locsData, cabData] = await Promise.all([
          fetchAllPages('/items/'),
          fetchAllPages('/locations/'),
          fetchAllPages('/cabinet-types/')
        ])
        items.value = itemsData
        locations.value = locsData
        cabinetTypes.value = cabData
      }
    } else {
      unit.value = bRes.data.unit
      checkoutForm.value.upfront_unit = bRes.data.unit
      returnForm.value.consumed_unit = bRes.data.unit
    }
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, 'QR code is invalid or not found.')
  } finally {
    loading.value = false
  }
}

async function submitAssignBottle() {
  assigning.value = true
  try {
    const payload = { ...assignForm.value }
    if (!payload.expiry_date) delete payload.expiry_date
    const { data } = await api.post(`/containers/${bottle.value.id}/assign/`, payload)
    $q.notify({
      type: data.storage_warning ? 'warning' : 'positive',
      message: data.storage_warning || `Linked ${data.item_name} to ${data.container_code}.`
    })
    await loadBottle()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to link bottle') })
  } finally {
    assigning.value = false
  }
}

async function submitUsage() {
  submitting.value = true
  try {
    const { data } = await api.post('/usage-logs/', {
      container: bottle.value.id,
      amount: amount.value,
      unit: unit.value,
      purpose: purpose.value,
      notes: notes.value,
      client_uuid: clientUuid
    })
    $q.notify({
      type: 'positive',
      message: data.status === 'pending_chemist' ? 'Submitted! Awaiting Chemist confirmation.' : 'Usage logged and stock updated.'
    })
    auth.fetchQueueCounts()
    router.push('/my-logs')
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to submit usage log') })
  } finally {
    submitting.value = false
  }
}

async function submitCheckout() {
  submittingCheckout.value = true
  try {
    const payload = {
      container: bottle.value.id,
      removal_scope: checkoutForm.value.removal_scope,
      destination_lab: checkoutForm.value.removal_scope === 'out_of_lab' ? checkoutForm.value.destination_lab : bottle.value.lab,
      destination_room: checkoutForm.value.destination_room,
      keeping_spot: checkoutForm.value.keeping_spot,
      supervisor_name: checkoutForm.value.supervisor_name,
      expected_return_at: new Date(checkoutForm.value.expected_return_at).toISOString(),
      purpose: checkoutForm.value.purpose,
      upfront_amount: checkoutForm.value.upfront_amount || null,
      upfront_unit: checkoutForm.value.upfront_unit
    }
    const { data } = await api.post('/container-checkouts/', payload)
    $q.notify({
      type: 'positive',
      message:
        data.status === 'pending_chemist'
          ? 'Removal request sent to Chemist for confirmation.'
          : 'Bottle marked Off-Shelf / Out of Lab.'
    })
    auth.fetchQueueCounts()
    await loadBottle()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to record removal') })
  } finally {
    submittingCheckout.value = false
  }
}

async function submitReturn() {
  returning.value = true
  try {
    await api.post(`/container-checkouts/${bottle.value.active_checkout.id}/return-bottle/`, {
      consumed_amount: returnForm.value.consumed_amount || null,
      consumed_unit: returnForm.value.consumed_unit,
      return_notes: returnForm.value.return_notes
    })
    $q.notify({ type: 'positive', message: 'Bottle returned to shelf.' })
    auth.fetchQueueCounts()
    await loadBottle()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to return bottle') })
  } finally {
    returning.value = false
  }
}

onMounted(loadBottle)
</script>
