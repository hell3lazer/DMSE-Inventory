<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 text-weight-bold">Notifications</div>
        <div class="text-caption text-grey-6">Compliance alerts, controlled substance requests, and review updates.</div>
      </div>
      <q-btn outline color="primary" label="Mark All Read" @click="markAllRead" />
    </div>

    <q-card class="dmse-card" flat>
      <q-list separator>
        <q-item v-for="n in items" :key="n.id" :class="n.is_read ? 'text-grey-7' : 'bg-blue-1 text-dark'">
          <q-item-section avatar>
            <q-icon :name="n.severity === 'critical' ? 'error' : 'notifications'" :color="n.severity === 'critical' ? 'negative' : 'primary'" />
          </q-item-section>
          <q-item-section>
            <q-item-label class="text-weight-bold">{{ n.title }}</q-item-label>
            <q-item-label caption>{{ n.message }}</q-item-label>
          </q-item-section>
          <q-item-section side>
            <q-btn v-if="!n.is_read" flat dense size="sm" label="Read" @click="markRead(n)" />
          </q-item-section>
        </q-item>
        <q-item v-if="!items.length">
          <q-item-section class="text-grey-6 q-pa-md">No notifications.</q-item-section>
        </q-item>
      </q-list>
    </q-card>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../services/api'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const items = ref([])

async function load() {
  const { data } = await api.get('/notifications/')
  items.value = data.results || data
}

async function markRead(n) {
  await api.post(`/notifications/${n.id}/mark-read/`)
  await load()
  await auth.fetchUnreadCount()
}

async function markAllRead() {
  await api.post('/notifications/mark-all-read/')
  await load()
  await auth.fetchUnreadCount()
}

onMounted(load)
</script>
