<template>
  <q-dialog :model-value="modelValue" @update:model-value="$emit('update:modelValue', $event)" persistent>
    <q-card class="dmse-card" style="width: 100%; max-width: 480px">
      <q-card-section class="row items-center justify-between">
        <div>
          <div class="text-h6 text-weight-bold text-negative">
            Delete {{ items.length }} {{ entityLabel }}
          </div>
          <div class="text-caption" style="color: var(--muted)">
            Clean records are deleted permanently. Records with protected audit history are safely retired/deactivated instead.
          </div>
        </div>
        <q-btn flat round dense icon="close" v-close-popup />
      </q-card-section>

      <q-separator />

      <q-card-section class="q-gutter-sm">
        <div class="text-caption text-weight-bold" style="color: var(--muted)">
          Selected preview:
        </div>
        <div class="row q-gutter-xs" style="max-height: 110px; overflow-y: auto">
          <q-chip
            v-for="item in items.slice(0, 20)"
            :key="item.id"
            dense
            size="sm"
            color="grey-2"
            text-color="dark"
          >
            {{ itemLabel(item) }}
          </q-chip>
          <q-chip v-if="items.length > 20" dense size="sm" color="primary" text-color="white">
            +{{ items.length - 20 }} more
          </q-chip>
        </div>

        <q-banner v-if="auth.isSysAdmin && entity !== 'storage_rules'" rounded class="bg-red-1 text-negative q-mt-sm">
          <q-checkbox
            v-model="forceCascade"
            color="negative"
            dense
            label="Force permanent delete (SysAdmin only — cascades dependent ledger/usage/checkout history)"
          />
        </q-banner>
      </q-card-section>

      <q-separator />

      <q-card-actions align="right" class="q-pa-md">
        <q-btn flat label="Cancel" v-close-popup :disable="loading" />
        <q-btn
          color="negative"
          icon="delete_forever"
          :label="forceCascade ? `Force Delete (${items.length})` : `Delete Selected (${items.length})`"
          :loading="loading"
          @click="confirmDelete"
        />
      </q-card-actions>
    </q-card>
  </q-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage } from '../services/api'
import { useAuthStore } from '../stores/auth'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  entity: { type: String, required: true },
  entityLabel: { type: String, default: 'record(s)' },
  items: { type: Array, default: () => [] }
})

const emit = defineEmits(['update:modelValue', 'deleted'])

const auth = useAuthStore()
const $q = useQuasar()
const forceCascade = ref(false)
const loading = ref(false)

watch(() => props.modelValue, (open) => {
  if (open) forceCascade.value = false
})

function itemLabel(r) {
  return r.container_code || r.asset_tag || r.username || r.sku || r.code || r.name || `#${r.id}`
}

async function confirmDelete() {
  loading.value = true
  try {
    const { data } = await api.post('/system/bulk-delete/', {
      entity: props.entity,
      ids: props.items.map((x) => x.id),
      force_cascade: forceCascade.value
    })
    const parts = []
    if (data.deleted_count) parts.push(`${data.deleted_count} deleted`)
    if (data.retired_count) parts.push(`${data.retired_count} retired/deactivated`)
    if (data.skipped_count) parts.push(`${data.skipped_count} skipped`)
    const summary = parts.join(', ') || 'No changes made.'
    const errText = data.errors?.length ? ` (${data.errors[0].label}: ${data.errors[0].error})` : ''
    $q.notify({
      type: data.errors?.length ? 'warning' : 'positive',
      message: `Bulk delete complete: ${summary}.${errText}`
    })
    emit('update:modelValue', false)
    emit('deleted', data)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Bulk delete failed') })
  } finally {
    loading.value = false
  }
}
</script>
