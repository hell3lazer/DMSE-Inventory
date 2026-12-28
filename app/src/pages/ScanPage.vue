<template>
  <q-page class="q-pa-md">
    <div class="row justify-center">
      <div class="col-12 col-md-9 col-lg-7 q-gutter-md">
        <q-card class="dmse-card">
          <q-card-section>
            <div class="text-h6 text-weight-bold">Scan Bottle QR Code</div>
            <div class="text-caption text-grey-6">
              Scan using a phone/laptop camera, upload a QR image/screenshot, or use a USB/Bluetooth handheld scanner.
            </div>
          </q-card-section>

          <q-card-section class="q-pt-none">
            <q-form @submit.prevent="resolveInput(manualCode)" class="row q-col-gutter-sm items-center">
              <div class="col">
                <q-input
                  v-model="manualCode"
                  outlined
                  dense
                  autofocus
                  label="Container Code (e.g. DMSE-CH-000001) or QR URL"
                  clearable
                />
              </div>
              <div class="col-auto">
                <q-btn type="submit" color="primary" icon="search" label="Lookup" :loading="resolving" />
              </div>
            </q-form>
          </q-card-section>

          <q-separator />

          <q-card-section>
            <div class="row items-center justify-between q-col-gutter-sm q-mb-md">
              <div class="col-12 col-sm-auto text-subtitle2 text-weight-bold">Camera & Image Scanner</div>
              <div class="col-12 col-sm-auto row q-gutter-xs items-center">
                <q-select
                  v-if="cameras.length > 1"
                  v-model="selectedCameraId"
                  :options="cameras"
                  option-value="id"
                  option-label="label"
                  emit-value
                  map-options
                  dense
                  outlined
                  style="min-width: 180px"
                  label="Camera"
                />
                <q-btn
                  v-if="!cameraActive"
                  color="primary"
                  icon="photo_camera"
                  label="Start Camera"
                  @click="startScanner"
                />
                <q-btn
                  v-else
                  color="negative"
                  outline
                  icon="videocam_off"
                  label="Stop Camera"
                  @click="stopScanner"
                />
                <q-btn
                  outline
                  color="secondary"
                  icon="image_search"
                  label="Scan Image"
                  @click="triggerImageUpload"
                />
                <input
                  ref="fileInputRef"
                  type="file"
                  accept="image/*"
                  style="display: none"
                  @change="onImageSelected"
                />
              </div>
            </div>

            <div id="qr-reader" style="width: 100%; max-width: 460px; margin: auto" />

            <q-banner v-if="cameraError" class="bg-amber-1 text-amber-10 q-mt-sm rounded-borders" dense>
              {{ cameraError }} — Tip: Use <strong>Scan Image</strong> or enter the container code above when testing over HTTP.
            </q-banner>
          </q-card-section>
        </q-card>

        <q-card v-if="recentScans.length" class="dmse-card">
          <q-card-section>
            <div class="text-subtitle2 text-weight-bold q-mb-sm">Recent Scans</div>
            <div class="row q-gutter-xs">
              <q-chip
                v-for="item in recentScans"
                :key="item.qr_token"
                clickable
                color="primary"
                text-color="white"
                icon="science"
                @click="router.push(`/q/${item.qr_token}`)"
              >
                {{ item.container_code }} · {{ item.item_name }}
              </q-chip>
            </div>
          </q-card-section>
        </q-card>
      </div>
    </div>
  </q-page>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useQuasar } from 'quasar'
import { Html5Qrcode } from 'html5-qrcode'
import api, { extractErrorMessage } from '../services/api'

const router = useRouter()
const $q = useQuasar()

const manualCode = ref('')
const resolving = ref(false)
const cameraActive = ref(false)
const cameraError = ref('')
const cameras = ref([])
const selectedCameraId = ref(null)
const fileInputRef = ref(null)
const recentScans = ref(JSON.parse(localStorage.getItem('dmse_recent_scans') || '[]'))

let html5Qr = null

function extractTokenOrCode(raw) {
  const val = (raw || '').trim()
  const match = val.match(/\/q\/([^/?#\s]+)/)
  return match ? match[1] : val
}

function saveRecent(bottle) {
  const filtered = recentScans.value.filter((x) => x.qr_token !== bottle.qr_token)
  const updated = [{ qr_token: bottle.qr_token, container_code: bottle.container_code, item_name: bottle.item_name }, ...filtered].slice(0, 6)
  recentScans.value = updated
  localStorage.setItem('dmse_recent_scans', JSON.stringify(updated))
}

async function resolveInput(raw) {
  const tokenOrCode = extractTokenOrCode(raw)
  if (!tokenOrCode) return
  resolving.value = true
  try {
    const { data } = await api.get('/containers/resolve-code/', { params: { code: tokenOrCode } })
    saveRecent(data)
    await stopScanner()
    router.push(`/q/${data.qr_token}`)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Bottle not found') })
  } finally {
    resolving.value = false
  }
}

async function loadCameras() {
  try {
    const list = await Html5Qrcode.getCameras()
    cameras.value = list || []
    if (list && list.length) {
      const back = list.find((c) => /back|rear|environment/i.test(c.label))
      selectedCameraId.value = (back || list[0]).id
    }
  } catch {
    cameras.value = []
  }
}

async function startScanner() {
  cameraError.value = ''
  try {
    if (!cameras.value.length) {
      await loadCameras()
    }
    html5Qr = new Html5Qrcode('qr-reader')
    cameraActive.value = true
    const cameraConfig = selectedCameraId.value ? selectedCameraId.value : { facingMode: 'environment' }
    await html5Qr.start(
      cameraConfig,
      { fps: 10, qrbox: { width: 240, height: 240 } },
      async (decodedText) => {
        await resolveInput(decodedText)
      }
    )
  } catch (err) {
    cameraActive.value = false
    cameraError.value = err?.message || 'Unable to start camera.'
  }
}

async function stopScanner() {
  if (html5Qr && cameraActive.value) {
    try {
      await html5Qr.stop()
      html5Qr.clear()
    } catch {
      // ignore cleanup errors
    }
  }
  cameraActive.value = false
}

function triggerImageUpload() {
  fileInputRef.value?.click()
}

async function onImageSelected(evt) {
  const file = evt.target.files?.[0]
  if (!file) return
  cameraError.value = ''
  try {
    await stopScanner()
    const fileScanner = new Html5Qrcode('qr-reader')
    const decodedText = await fileScanner.scanFile(file, true)
    await resolveInput(decodedText)
  } catch (err) {
    $q.notify({ type: 'negative', message: 'No QR code detected in the selected image.' })
    cameraError.value = err?.message || ''
  } finally {
    evt.target.value = ''
  }
}

onMounted(loadCameras)
onBeforeUnmount(() => {
  stopScanner()
})
</script>
