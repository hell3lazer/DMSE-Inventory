<template>
  <q-layout view="lHh Lpr lFf">
    <q-page-container>
      <q-page class="column" style="min-height: 100vh">
        <div class="col flex flex-center q-pa-md">
          <q-card class="dmse-card overflow-hidden dmse-fade-in" style="width: 100%; max-width: 460px">
            <!-- Brand Hero Band -->
            <div class="dmse-hero q-pa-lg text-center">
              <div style="position: relative; z-index: 2">
                <div
                  class="bg-white inline-block q-px-md q-py-sm q-mb-md"
                  style="border-radius: 12px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25)"
                >
                  <img src="/dmse-logo.png" alt="Department of Materials Science and Engineering" style="height: 52px; width: auto; display: block" />
                </div>
                <div class="q-mb-xs">
                  <span class="dmse-kicker">University of Moratuwa</span>
                </div>
                <div class="text-h5 text-weight-bolder text-white q-mt-sm" style="letter-spacing: -0.02em">
                  DMSE Inventory
                </div>
              </div>
            </div>

            <!-- Sign-In Form -->
            <q-card-section class="q-pa-lg">
              <q-banner
                v-if="authError"
                rounded
                class="q-mb-md"
                :class="authError.tone === 'warning' ? 'bg-amber-1 text-amber-10' : 'bg-red-1 text-negative'"
              >
                <template v-slot:avatar>
                  <q-icon :name="authError.tone === 'warning' ? 'lock_clock' : 'error_outline'" />
                </template>
                <div class="text-weight-bold text-body2">{{ authError.title }}</div>
                <div class="text-caption">{{ authError.message }}</div>
              </q-banner>

              <q-form @submit.prevent="onSubmit" class="q-gutter-md">
                <q-input
                  v-model="username"
                  label="Username"
                  outlined
                  dense
                  autofocus
                  autocomplete="username"
                  required
                  @update:model-value="authError = null"
                >
                  <template v-slot:prepend><q-icon name="person_outline" /></template>
                </q-input>

                <q-input
                  v-model="password"
                  label="Password"
                  :type="showPassword ? 'text' : 'password'"
                  outlined
                  dense
                  autocomplete="current-password"
                  required
                  @update:model-value="authError = null"
                >
                  <template v-slot:prepend><q-icon name="lock_outline" /></template>
                  <template v-slot:append>
                    <q-icon
                      :name="showPassword ? 'visibility_off' : 'visibility'"
                      class="cursor-pointer"
                      @click="showPassword = !showPassword"
                    />
                  </template>
                </q-input>

                <q-btn
                  type="submit"
                  unelevated
                  label="Sign In"
                  class="full-width q-py-sm dmse-gradient-btn"
                  :loading="loading"
                />
              </q-form>

              <div class="row items-center q-my-md">
                <q-separator class="col" />
                <span class="q-px-sm text-caption" style="color: var(--muted)">OR</span>
                <q-separator class="col" />
              </div>

              <q-btn
                outline
                color="primary"
                icon="visibility"
                label="Continue as Guest"
                class="full-width q-py-xs"
                no-caps
                :loading="guestLoading"
                @click="onGuestLogin"
              />
            </q-card-section>
          </q-card>
        </div>

        <footer class="dmse-minimal-footer">
          <small>&copy; {{ currentYear }} DMSE - University of Moratuwa</small>
        </footer>
      </q-page>
    </q-page-container>
  </q-layout>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { extractAuthError } from '../services/api'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const username = ref('')
const password = ref('')
const showPassword = ref(false)
const loading = ref(false)
const guestLoading = ref(false)
const authError = ref(null)
const currentYear = new Date().getFullYear()

function resolvePostLoginRoute() {
  const redirect = route.query.redirect
  if (typeof redirect === 'string' && redirect.startsWith('/q/')) {
    return redirect
  }
  return auth.defaultLandingRoute
}

async function onSubmit() {
  authError.value = null
  loading.value = true
  try {
    const user = await auth.login(username.value.trim(), password.value)
    const target = resolvePostLoginRoute()
    if (user.must_change_password) {
      router.push({ path: '/change-password', query: { redirect: target } })
    } else {
      router.push(target)
    }
  } catch (err) {
    authError.value = extractAuthError(err)
  } finally {
    loading.value = false
  }
}

async function onGuestLogin() {
  authError.value = null
  guestLoading.value = true
  try {
    await auth.loginAsGuest()
    const redirect = route.query.redirect
    if (typeof redirect === 'string' && redirect.startsWith('/q/')) {
      router.push(redirect)
    } else {
      router.push('/inventory')
    }
  } catch (err) {
    authError.value = extractAuthError(err)
  } finally {
    guestLoading.value = false
  }
}
</script>
