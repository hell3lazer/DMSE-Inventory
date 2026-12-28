<template>
  <q-layout view="lHh Lpr lFf">
    <q-page-container>
      <q-page class="flex flex-center q-pa-md">
        <q-card class="dmse-card q-pa-lg" style="width: 100%; max-width: 440px">
          <q-card-section class="q-px-none q-pt-none">
            <div class="text-h6 text-weight-bold">
              {{ auth.mustChangePassword ? 'Password Change Required' : 'Change Password' }}
            </div>
            <div v-if="auth.mustChangePassword" class="text-caption text-warning text-weight-medium q-mt-xs">
              First-time or reset login detected. Please choose a personal password (at least 10 characters) before continuing.
            </div>
          </q-card-section>

          <q-form @submit.prevent="onSubmit" class="q-gutter-md">
            <q-input v-model="oldPassword" label="Current / Temporary Password" type="password" outlined dense required />
            <q-input v-model="newPassword" label="New Password" type="password" outlined dense required />
            <q-input v-model="confirmPassword" label="Confirm New Password" type="password" outlined dense required />
            <div class="row q-gutter-sm">
              <q-btn type="submit" color="primary" label="Update Password" class="col" :loading="loading" />
              <q-btn v-if="!auth.mustChangePassword" flat label="Cancel" @click="router.back()" />
              <q-btn v-else flat color="negative" label="Sign Out" @click="logout" />
            </div>
          </q-form>
        </q-card>
      </q-page>
    </q-page-container>
  </q-layout>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuasar } from 'quasar'
import { useAuthStore } from '../stores/auth'
import { extractErrorMessage } from '../services/api'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const $q = useQuasar()

const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const loading = ref(false)

async function onSubmit() {
  if (newPassword.value !== confirmPassword.value) {
    $q.notify({ type: 'negative', message: 'New passwords do not match.' })
    return
  }
  loading.value = true
  try {
    await auth.changePassword(oldPassword.value, newPassword.value)
    $q.notify({ type: 'positive', message: 'Password updated successfully.' })
    router.push(route.query.redirect || '/scan')
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err, 'Failed to change password') })
  } finally {
    loading.value = false
  }
}

function logout() {
  auth.logout()
  router.push('/login')
}
</script>
