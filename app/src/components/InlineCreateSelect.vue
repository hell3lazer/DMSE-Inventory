<template>
  <div>
    <q-select
      :model-value="modelValue"
      @update:model-value="$emit('update:modelValue', $event)"
      :options="filteredOptions"
      :option-value="optionValue"
      :option-label="optionLabel"
      emit-value
      map-options
      use-input
      input-debounce="0"
      fill-input
      hide-selected
      outlined
      dense
      :clearable="clearable"
      :label="label"
      :disable="disable"
      @filter="onFilter"
    >
      <template v-slot:no-option>
        <q-item>
          <q-item-section class="text-grey-7 text-caption">
            No matching {{ entityLabel }} found.
          </q-item-section>
          <q-item-section side v-if="canCreate">
            <q-btn
              dense
              flat
              no-caps
              color="accent"
              icon="add"
              :label="`Add &quot;${typedText || 'new'}&quot;`"
              @click="openQuickCreate"
            />
          </q-item-section>
        </q-item>
      </template>

      <template v-slot:after-options v-if="canCreate">
        <q-separator />
        <q-item clickable v-ripple class="text-accent text-weight-bold" @click="openQuickCreate">
          <q-item-section avatar style="min-width: 32px">
            <q-icon name="add_circle" color="accent" size="20px" />
          </q-item-section>
          <q-item-section>
            {{ typedText ? `Create new ${entityLabel}: "${typedText}"` : `+ Create new ${entityLabel}` }}
          </q-item-section>
        </q-item>
      </template>
    </q-select>

    <!-- Quick Inline Creation Dialog -->
    <q-dialog v-model="dialogOpen" persistent>
      <q-card class="dmse-card" style="width: 100%; max-width: 420px">
        <q-card-section class="row items-center justify-between">
          <div class="text-h6 text-weight-bold">Add New {{ entityLabel }}</div>
          <q-btn flat round dense icon="close" v-close-popup />
        </q-card-section>
        <q-separator />

        <q-card-section class="q-gutter-y-sm">
          <!-- Chemical / Equipment Catalogue Item -->
          <template v-if="entity === 'item' || entity === 'equipment_item'">
            <q-input v-model="form.name" outlined dense autofocus label="Name *" />
            <div class="row q-col-gutter-sm">
              <q-select
                v-model="form.item_type"
                :options="entity === 'equipment_item' ? ['equipment', 'glassware'] : ['chemical', 'glassware', 'equipment', 'consumable']"
                outlined dense label="Type *" class="col-6"
              />
              <q-input v-model="form.default_unit" outlined dense label="Default Unit *" class="col-6" />
            </div>
            <q-input v-if="form.item_type === 'chemical'" v-model="form.cas_number" outlined dense label="CAS Number (optional)" />
            <div v-if="auth.isSysAdmin">
              <q-input v-model="form.sku" outlined dense label="SKU (SysAdmin override, optional)" />
            </div>
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              SKU auto-assigned by system
            </div>
          </template>

          <!-- Lab (SysAdmin only) -->
          <template v-else-if="entity === 'lab'">
            <q-input v-model="form.code" outlined dense autofocus label="Lab Code (e.g. DMSE-SYN) *" />
            <q-input v-model="form.name" outlined dense label="Lab Name *" />
          </template>

          <!-- Location -->
          <template v-else-if="entity === 'location'">
            <q-select
              v-model="form.lab"
              :options="labs"
              option-value="id"
              :option-label="(l) => `${l.code} — ${l.name}`"
              emit-value map-options outlined dense label="Lab *"
            />
            <q-select
              v-model="form.cabinet_type"
              :options="cabinetTypes"
              option-value="id"
              option-label="name"
              emit-value map-options outlined dense label="Cabinet Type *"
            />
            <q-input v-model="form.name" outlined dense autofocus label="Location Name *" />
            <div class="row q-col-gutter-sm">
              <q-input v-model="form.cabinet" outlined dense label="Cabinet" class="col-4" />
              <q-input v-model="form.row" outlined dense label="Row" class="col-4" />
              <q-input v-model="form.column" outlined dense label="Column" class="col-4" />
            </div>
            <q-input v-if="auth.isSysAdmin" v-model="form.code" outlined dense label="Location Code (SysAdmin override, optional)" />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              Location code auto-assigned by system
            </div>
          </template>

          <!-- Cabinet Type / Storage Group / Supplier -->
          <template v-else-if="entity === 'cabinet_type' || entity === 'storage_group' || entity === 'supplier'">
            <q-input v-model="form.name" outlined dense autofocus :label="`${entityLabel} Name *`" />
            <q-input v-if="auth.isSysAdmin" v-model="form.code" outlined dense :label="`${entityLabel} Code (SysAdmin override, optional)`" />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              Code auto-assigned by system
            </div>
            <q-input v-if="entity === 'supplier'" v-model="form.email" type="email" outlined dense label="Email (optional)" />
            <q-input v-else v-model="form.description" outlined dense label="Description (optional)" />
          </template>

          <!-- Unit (client-side quick add) -->
          <template v-else-if="entity === 'unit'">
            <q-input v-model="form.name" outlined dense autofocus label="Unit Symbol (e.g. mL, L, g, kg, pcs) *" />
          </template>
        </q-card-section>

        <q-separator />
        <q-card-actions align="right" class="q-pa-md">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Save & Select" :loading="saving" @click="submitCreate" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'

const props = defineProps({
  modelValue: { type: [Number, String, Object, null], default: null },
  options: { type: Array, default: () => [] },
  optionValue: { type: [String, Function], default: 'id' },
  optionLabel: { type: [String, Function], default: 'name' },
  label: { type: String, required: true },
  clearable: { type: Boolean, default: false },
  disable: { type: Boolean, default: false },
  entity: { type: String, required: true }, // item | equipment_item | lab | location | cabinet_type | storage_group | supplier | unit
  defaultLabId: { type: [Number, String, null], default: null },
  labs: { type: Array, default: () => [] },
  cabinetTypes: { type: Array, default: () => [] }
})

const emit = defineEmits(['update:modelValue', 'created'])

const auth = useAuthStore()
const $q = useQuasar()
const typedText = ref('')
const filteredOptions = ref([...props.options])
const dialogOpen = ref(false)
const saving = ref(false)
const form = ref({})

watch(() => props.options, (opts) => {
  filteredOptions.value = [...opts]
}, { deep: true })

const entityLabel = computed(() => ({
  item: 'Chemical / Item',
  equipment_item: 'Equipment Item',
  lab: 'Lab',
  location: 'Location',
  cabinet_type: 'Cabinet Type',
  storage_group: 'Storage Group',
  supplier: 'Supplier',
  unit: 'Unit'
}[props.entity] || 'Item'))

const canCreate = computed(() => {
  if (auth.isGuest) return false
  if (props.entity === 'unit') return true
  if (props.entity === 'lab') return auth.isSysAdmin
  if (['item', 'equipment_item', 'cabinet_type', 'storage_group'].includes(props.entity)) {
    return auth.canManageCatalogue
  }
  if (['location', 'supplier'].includes(props.entity)) {
    return auth.canAdjustOrImport
  }
  return false
})

function resolveLabel(opt) {
  if (typeof props.optionLabel === 'function') return props.optionLabel(opt)
  if (typeof opt === 'string') return opt
  return opt?.[props.optionLabel] ?? ''
}

function onFilter(val, update) {
  typedText.value = (val || '').trim()
  update(() => {
    const q = typedText.value.toLowerCase()
    if (!q) {
      filteredOptions.value = [...props.options]
    } else {
      filteredOptions.value = props.options.filter((opt) => String(resolveLabel(opt)).toLowerCase().includes(q))
    }
  })
}

function openQuickCreate() {
  const prefill = typedText.value || ''
  if (props.entity === 'item') {
    form.value = { name: prefill, item_type: 'chemical', default_unit: 'mL', cas_number: '', sku: '' }
  } else if (props.entity === 'equipment_item') {
    form.value = { name: prefill, item_type: 'equipment', default_unit: 'pcs', sku: '' }
  } else if (props.entity === 'lab') {
    form.value = { code: '', name: prefill }
  } else if (props.entity === 'location') {
    form.value = {
      lab: props.defaultLabId || props.labs[0]?.id || null,
      cabinet_type: props.cabinetTypes[0]?.id || null,
      name: prefill,
      cabinet: '',
      row: '',
      column: '',
      code: ''
    }
  } else {
    form.value = { name: prefill, code: '', description: '', email: '' }
  }
  dialogOpen.value = true
}

async function submitCreate() {
  if (props.entity === 'unit') {
    const unitVal = (form.value.name || '').trim()
    if (!unitVal) return
    emit('created', unitVal)
    emit('update:modelValue', unitVal)
    dialogOpen.value = false
    return
  }

  saving.value = true
  try {
    let endpoint = ''
    let payload = {}
    if (props.entity === 'item' || props.entity === 'equipment_item') {
      endpoint = '/items/'
      payload = {
        name: form.value.name,
        item_type: form.value.item_type,
        default_unit: form.value.default_unit || 'mL',
        sku: auth.isSysAdmin ? (form.value.sku || '') : ''
      }
      if (form.value.item_type === 'chemical') {
        payload.chemical_profile = { cas_number: form.value.cas_number || '' }
      }
    } else if (props.entity === 'lab') {
      endpoint = '/labs/'
      payload = { code: form.value.code, name: form.value.name, is_active: true }
    } else if (props.entity === 'location') {
      endpoint = '/locations/'
      payload = {
        lab: form.value.lab,
        cabinet_type: form.value.cabinet_type,
        name: form.value.name,
        cabinet: form.value.cabinet || '',
        row: form.value.row || '',
        column: form.value.column || '',
        code: auth.isSysAdmin ? (form.value.code || '') : '',
        is_active: true
      }
    } else if (props.entity === 'cabinet_type') {
      endpoint = '/cabinet-types/'
      payload = { name: form.value.name, code: auth.isSysAdmin ? (form.value.code || '') : '', description: form.value.description || '', is_active: true }
    } else if (props.entity === 'storage_group') {
      endpoint = '/storage-groups/'
      payload = { name: form.value.name, code: auth.isSysAdmin ? (form.value.code || '') : '', description: form.value.description || '' }
    } else if (props.entity === 'supplier') {
      endpoint = '/suppliers/'
      payload = { name: form.value.name, code: auth.isSysAdmin ? (form.value.code || '') : '', email: form.value.email || '', is_active: true }
    }

    const { data } = await api.post(endpoint, payload)
    emit('created', data)
    emit('update:modelValue', data.id)
    $q.notify({ type: 'positive', message: `Added ${entityLabel.value}: ${data.name || data.code}` })
    dialogOpen.value = false
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    saving.value = false
  }
}
</script>
