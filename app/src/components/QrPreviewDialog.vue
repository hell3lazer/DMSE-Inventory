<template>
  <q-dialog :model-value="modelValue" @update:model-value="$emit('update:modelValue', $event)">
    <q-card class="dmse-card" style="min-width: 340px; max-width: 440px; width: 100%">
      <q-card-section class="row items-center justify-between">
        <div>
          <div class="text-overline text-primary">{{ container?.container_code }}</div>
          <div class="text-h6 text-weight-bold">{{ container?.item_name }}</div>
          <div class="text-caption text-grey-6">
            {{ container?.lab_code }} · {{ container?.location_name || 'Unassigned' }} · QR v{{ container?.qr_version }}
          </div>
        </div>
        <q-btn flat round dense icon="close" v-close-popup />
      </q-card-section>

      <q-separator />

      <q-card-section class="flex flex-center column q-pa-lg">
        <q-spinner v-if="loadingSvg" size="42px" color="primary" />
        <div
          v-else-if="svgMarkup"
          class="bg-white q-pa-md rounded-borders"
          style="border: 1px solid #e2e8f0"
          v-html="svgMarkup"
        />
        <div class="text-caption text-grey-6 q-mt-sm text-center" style="word-break: break-all">
          {{ container?.qr_url }}
        </div>
      </q-card-section>

      <q-separator />

      <q-card-actions class="q-pa-md row q-gutter-sm justify-between">
        <div class="row q-gutter-xs">
          <q-btn outline color="primary" icon="content_copy" label="Copy URL" size="sm" @click="copyUrl" />
          <q-btn
            v-if="auth.canPrintQR"
            color="primary"
            icon="picture_as_pdf"
            label="Print Label"
            size="sm"
            :loading="printing"
            @click="printSingle"
          />
        </div>
        <q-btn
          v-if="auth.canVoidQR"
          flat
          color="negative"
          icon="refresh"
          label="Void & Rotate"
          size="sm"
          @click="rotate"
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
  container: { type: Object, default: null }
})

const emit = defineEmits(['update:modelValue', 'rotated'])

const auth = useAuthStore()
const $q = useQuasar()
const svgMarkup = ref('')
const loadingSvg = ref(false)
const printing = ref(false)

async function fetchSvg() {
  if (!props.modelValue || !props.container?.id) return
  loadingSvg.value = true
  try {
    const { data } = await api.get(`/containers/${props.container.id}/qr-svg/`, { responseType: 'text' })
    svgMarkup.value = data
  } catch (err) {
    svgMarkup.value = ''
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to load QR preview') })
  } finally {
    loadingSvg.value = false
  }
}

watch(() => [props.modelValue, props.container?.id, props.container?.qr_version], fetchSvg, { immediate: true })

async function copyUrl() {
  if (!props.container?.qr_url) return
  await navigator.clipboard.writeText(props.container.qr_url)
  $q.notify({ type: 'positive', message: 'Bottle QR link copied to clipboard.' })
}

async function printSingle() {
  printing.value = true
  try {
    const resp = await api.post(
      '/containers/labels/pdf/',
      { container_ids: [props.container.id], preset: 'avery_l7160', start_offset: 0 },
      { responseType: 'blob' }
    )
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `${props.container.container_code}_qr.pdf`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    printing.value = false
  }
}

function rotate() {
  $q.dialog({
    title: 'Void & Rotate QR Label',
    message: `Existing printed QR stickers for ${props.container.container_code} will stop working immediately.`,
    cancel: true
  }).onOk(async () => {
    try {
      const { data } = await api.post(`/containers/${props.container.id}/rotate-qr/`, { reason: 'Rotated from preview' })
      $q.notify({ type: 'info', message: `QR rotated to v${data.qr_version}.` })
      emit('rotated', data)
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}
</script>
