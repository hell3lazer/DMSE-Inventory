<template>
  <q-layout view="lHh Lpr lFf">
    <q-header class="dmse-header">
      <q-toolbar class="q-px-md" style="min-height: 64px">
        <q-btn flat dense round icon="menu" @click="drawer = !drawer" aria-label="Menu" />

        <router-link :to="auth.defaultLandingRoute" class="row items-center no-wrap q-ml-sm q-mr-md" style="text-decoration: none; color: inherit">
          <img src="/dmse-logo.png" alt="DMSE" class="dmse-logo-img q-mr-sm lt-lg" />
          <div class="text-subtitle1 text-weight-bold ellipsis gt-xs">{{ routeTitle }}</div>
        </router-link>

        <div class="col q-px-sm flex flex-center">
          <GlobalQuickSearch />
        </div>

        <q-chip v-if="auth.isGuest" dense square class="dmse-guest-badge gt-sm q-mr-sm">
          <q-icon name="visibility" size="14px" class="q-mr-xs" />
          Guest · Read-Only
        </q-chip>

        <q-btn
          unelevated
          rounded
          dense
          icon="qr_code_scanner"
          label="Scan QR"
          to="/scan"
          class="dmse-gradient-btn q-px-md q-mr-sm gt-xs"
        />

        <q-btn
          flat
          round
          dense
          :icon="$q.dark.isActive ? 'light_mode' : 'dark_mode'"
          @click="toggleDark"
          title="Toggle Dark Mode"
          class="q-mr-xs"
        />

        <q-btn v-if="!auth.isGuest" flat round dense icon="notifications" to="/notifications" title="Notifications" class="q-mr-xs">
          <q-badge v-if="auth.unreadCount > 0" color="accent" floating>{{ auth.unreadCount }}</q-badge>
        </q-btn>

        <q-btn
          v-if="auth.isGuest"
          outline
          dense
          rounded
          no-caps
          color="primary"
          icon="login"
          label="Sign In"
          @click="handleLogout"
          class="q-px-md"
        />

        <q-btn-dropdown
          v-else
          flat
          dense
          no-caps
          rounded
          icon="account_circle"
          :label="$q.screen.gt.xs ? (auth.user?.username || 'Account') : ''"
        >
          <q-list style="min-width: 240px">
            <q-item-label header>
              <div class="text-weight-bold">{{ auth.user?.full_name }}</div>
              <div class="text-caption text-grey-6 q-mt-xs">{{ roleBadgesText }}</div>
            </q-item-label>
            <q-separator />
            <q-item clickable v-close-popup to="/change-password">
              <q-item-section avatar><q-icon name="lock_reset" /></q-item-section>
              <q-item-section>Change Password</q-item-section>
            </q-item>
            <q-item clickable v-close-popup @click="handleLogout">
              <q-item-section avatar><q-icon name="logout" color="negative" /></q-item-section>
              <q-item-section class="text-negative">Sign Out</q-item-section>
            </q-item>
          </q-list>
        </q-btn-dropdown>
      </q-toolbar>
    </q-header>

    <q-drawer v-model="drawer" show-if-above bordered :breakpoint="950" :width="274" class="dmse-drawer">
      <div class="q-pa-md row items-center no-wrap q-gutter-sm">
        <img src="/dmse-logo.png" alt="Department of Materials Science and Engineering" style="width: 52px; height: auto" />
        <div style="min-width: 0">
          <div class="text-subtitle1 text-weight-bolder ellipsis" style="line-height: 1.2">DMSE Inventory</div>
          <div class="text-caption" style="color: var(--muted)">University of Moratuwa</div>
        </div>
      </div>
      <q-separator />

      <!-- Stepwise Workflow Navigation -->
      <q-list padding>
        <!-- Overview -->
        <template v-if="!auth.isGuest && auth.canViewDashboard">
          <q-item-label header class="text-overline" style="color: var(--muted)">Overview</q-item-label>
          <q-item clickable v-ripple to="/dashboard" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="insights" /></q-item-section>
            <q-item-section>Dashboard</q-item-section>
          </q-item>
          <q-separator class="q-my-sm" />
        </template>

        <!-- Step 1: Lab & Catalogue Setup -->
        <q-item-label header class="text-overline" style="color: var(--muted)">1. Lab & Catalogue Setup</q-item-label>
        <q-item v-if="!auth.isGuest && (auth.isSysAdmin || auth.isChemist || auth.isTechnicalOfficer || auth.isAcademicStaff)" clickable v-ripple to="/labs" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="meeting_room" /></q-item-section>
          <q-item-section>Labs, Cabinets & Storage</q-item-section>
        </q-item>
        <q-item clickable v-ripple to="/catalogue" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="menu_book" /></q-item-section>
          <q-item-section>Chemical Catalogue</q-item-section>
        </q-item>

        <!-- Step 2: Stock & QR Onboarding -->
        <q-separator class="q-my-sm" />
        <q-item-label header class="text-overline" style="color: var(--muted)">2. Stock & QR Onboarding</q-item-label>
        <q-item clickable v-ripple to="/inventory" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="science" /></q-item-section>
          <q-item-section>Containers & Stock</q-item-section>
        </q-item>
        <q-item clickable v-ripple to="/equipment" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="biotech" /></q-item-section>
          <q-item-section>{{ auth.isGuest ? 'Equipment Assets' : 'Equipment & Borrowing' }}</q-item-section>
        </q-item>
        <q-item v-if="auth.canPrintQR" clickable v-ripple to="/qr-labels" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="qr_code_2" /></q-item-section>
          <q-item-section>QR Label Studio</q-item-section>
        </q-item>

        <!-- Step 3: Daily Lab Operations -->
        <q-separator class="q-my-sm" />
        <q-item-label header class="text-overline" style="color: var(--muted)">3. Daily Lab Operations</q-item-label>
        <q-item clickable v-ripple to="/scan" class="dmse-nav-item" active-class="dmse-nav-active">
          <q-item-section avatar><q-icon name="qr_code_scanner" /></q-item-section>
          <q-item-section>Scan Bottle QR</q-item-section>
        </q-item>
        <template v-if="!auth.isGuest">
          <q-item clickable v-ripple to="/off-shelf" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="outbox" /></q-item-section>
            <q-item-section>Off-Shelf & Out-of-Lab</q-item-section>
            <q-item-section side v-if="auth.queueCounts.activeOffShelf > 0">
              <q-badge color="warning" text-color="black">{{ auth.queueCounts.activeOffShelf }}</q-badge>
            </q-item-section>
          </q-item>
          <q-item v-if="auth.canSubmitUsage" clickable v-ripple to="/my-logs" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="history" /></q-item-section>
            <q-item-section>My Usage Logs</q-item-section>
          </q-item>
        </template>

        <!-- Step 4: Approvals & Compliance -->
        <template v-if="!auth.isGuest && (auth.canReviewLogs || auth.canConfirmControlled || auth.isAcademicStaff || auth.isSysAdmin)">
          <q-separator class="q-my-sm" />
          <q-item-label header class="text-overline" style="color: var(--muted)">4. Approvals & Compliance</q-item-label>
          <q-item v-if="auth.canReviewLogs" clickable v-ripple to="/review-queue" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="fact_check" /></q-item-section>
            <q-item-section>Lab Review Queue</q-item-section>
            <q-item-section side v-if="auth.queueCounts.pendingReview > 0">
              <q-badge color="primary">{{ auth.queueCounts.pendingReview }}</q-badge>
            </q-item-section>
          </q-item>
          <q-item v-if="auth.canConfirmControlled" clickable v-ripple to="/controlled-confirmations" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="verified_user" /></q-item-section>
            <q-item-section>Controlled Approvals</q-item-section>
            <q-item-section side v-if="auth.queueCounts.pendingControlled > 0">
              <q-badge color="accent">{{ auth.queueCounts.pendingControlled }}</q-badge>
            </q-item-section>
          </q-item>
          <q-item v-if="auth.canReviewLogs || auth.isAcademicStaff || auth.isSysAdmin" clickable v-ripple to="/compliance" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="health_and_safety" /></q-item-section>
            <q-item-section>Compliance & Audits</q-item-section>
          </q-item>
        </template>

        <!-- Step 5: Data, Duplicates & Users -->
        <template v-if="!auth.isGuest && (auth.canExportInventory || auth.isSysAdmin || auth.canProvisionStudents)">
          <q-separator class="q-my-sm" />
          <q-item-label header class="text-overline" style="color: var(--muted)">5. Data, Duplicates & Users</q-item-label>
          <q-item v-if="auth.canExportInventory" clickable v-ripple to="/import" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="import_export" /></q-item-section>
            <q-item-section>Import & Export Hub</q-item-section>
          </q-item>
          <q-item v-if="auth.isSysAdmin" clickable v-ripple to="/duplicates" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="merge_type" /></q-item-section>
            <q-item-section>Duplicate Finder & Merge</q-item-section>
          </q-item>
          <q-item v-if="auth.canProvisionStudents" clickable v-ripple to="/users" class="dmse-nav-item" active-class="dmse-nav-active">
            <q-item-section avatar><q-icon name="group_add" /></q-item-section>
            <q-item-section>Users & Provisioning</q-item-section>
          </q-item>
        </template>
      </q-list>
    </q-drawer>

    <q-page-container class="dmse-mobile-pad">
      <div class="dmse-fade-in">
        <router-view />
      </div>
      <footer class="dmse-minimal-footer gt-sm q-mt-xl">
        <small>&copy; {{ currentYear }} DMSE - University of Moratuwa</small>
      </footer>
    </q-page-container>

    <q-footer bordered class="lt-md" :class="$q.dark.isActive ? 'bg-dark text-white' : 'bg-white text-dark'">
      <q-tabs dense active-color="accent" indicator-color="transparent" class="text-grey-7">
        <q-route-tab to="/inventory" icon="science" label="Stock" />
        <q-route-tab to="/scan" icon="qr_code_scanner" label="Scan" />
        <q-route-tab v-if="!auth.isGuest" to="/off-shelf" icon="outbox" label="Off-Shelf" />
        <q-route-tab v-if="auth.isGuest" to="/catalogue" icon="menu_book" label="Catalogue" />
        <q-route-tab v-if="auth.canSubmitUsage" to="/my-logs" icon="history" label="Logs" />
        <q-tab icon="menu" label="Menu" @click="drawer = !drawer" />
      </q-tabs>
    </q-footer>
  </q-layout>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuasar } from 'quasar'
import { useAuthStore } from '../stores/auth'
import GlobalQuickSearch from '../components/GlobalQuickSearch.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const $q = useQuasar()
const drawer = ref(false)
const currentYear = new Date().getFullYear()

const routeTitle = computed(() => route.meta?.title || 'DMSE Inventory')

const roleBadgesText = computed(() => {
  const g = auth.user?.roles?.global_roles || []
  const l = (auth.user?.roles?.lab_roles || []).map((r) => `${r.lab_code}:${r.role}`)
  return [...g, ...l].join(' | ') || 'User'
})

function toggleDark() {
  $q.dark.toggle()
  localStorage.setItem('dmse_dark_mode', String($q.dark.isActive))
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}

onMounted(() => {
  if (!auth.isGuest) {
    auth.fetchUnreadCount()
    auth.fetchQueueCounts()
  }
})
</script>
