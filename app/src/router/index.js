import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('../pages/LoginPage.vue'),
    meta: { public: true }
  },
  {
    path: '/change-password',
    name: 'change-password',
    component: () => import('../pages/ChangePasswordPage.vue'),
    meta: { allowMustChangePassword: true }
  },
  {
    path: '/',
    component: () => import('../layouts/MainLayout.vue'),
    children: [
      {
        path: '',
        name: 'home',
        redirect: () => useAuthStore().defaultLandingRoute
      },
      { path: 'scan', name: 'scan', component: () => import('../pages/ScanPage.vue'), meta: { title: 'Scan Bottle QR', allowGuest: true } },
      { path: 'q/:token', name: 'bottle-card', component: () => import('../pages/BottleCardPage.vue'), meta: { title: 'Bottle Card', allowGuest: true } },
      { path: 'my-logs', name: 'my-logs', component: () => import('../pages/MyLogsPage.vue'), meta: { title: 'My Usage Logs' } },
      { path: 'off-shelf', name: 'off-shelf', component: () => import('../pages/OffShelfPage.vue'), meta: { title: 'Off-Shelf & Out-of-Lab' } },
      { path: 'review-queue', name: 'review-queue', component: () => import('../pages/ReviewQueuePage.vue'), meta: { title: 'Lab Review Queue' } },
      { path: 'controlled-confirmations', name: 'controlled-confirmations', component: () => import('../pages/ControlledQueuePage.vue'), meta: { title: 'Controlled Approvals' } },
      { path: 'inventory', name: 'inventory', component: () => import('../pages/InventoryPage.vue'), meta: { title: 'Containers & Stock', allowGuest: true } },
      { path: 'qr-labels', name: 'qr-labels', component: () => import('../pages/QRLabelsPage.vue'), meta: { title: 'QR Label Studio' } },
      { path: 'catalogue', name: 'catalogue', component: () => import('../pages/CataloguePage.vue'), meta: { title: 'Chemical Catalogue', allowGuest: true } },
      { path: 'import', name: 'import', component: () => import('../pages/ImportPage.vue'), meta: { title: 'Import & Export Hub' } },
      { path: 'duplicates', name: 'duplicates', component: () => import('../pages/DuplicatesPage.vue'), meta: { title: 'Duplicate Finder & Merge' } },
      { path: 'compliance', name: 'compliance', component: () => import('../pages/CompliancePage.vue'), meta: { title: 'Compliance & Audits' } },
      { path: 'dashboard', name: 'dashboard', component: () => import('../pages/DashboardPage.vue'), meta: { title: 'Department Dashboard' } },
      { path: 'equipment', name: 'equipment', component: () => import('../pages/EquipmentPage.vue'), meta: { title: 'Equipment Assets', allowGuest: true } },
      { path: 'users', name: 'users', component: () => import('../pages/UsersProvisioningPage.vue'), meta: { title: 'Users & Provisioning' } },
      { path: 'labs', name: 'labs', component: () => import('../pages/LabsPage.vue'), meta: { title: 'Labs & Storage' } },
      { path: 'notifications', name: 'notifications', component: () => import('../pages/NotificationsPage.vue'), meta: { title: 'Notifications' } }
    ]
  },
  {
    path: '/:catchAll(.*)*',
    redirect: () => useAuthStore().defaultLandingRoute
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  if (to.meta.public) {
    if (auth.isAuthenticated && !auth.mustChangePassword) {
      const target = to.query.redirect
      if (typeof target === 'string' && target.startsWith('/') && target !== '/login') {
        if (auth.isGuest && !['/inventory', '/scan', '/catalogue', '/equipment'].some((p) => target === p || target.startsWith('/q/'))) {
          return '/inventory'
        }
        return target
      }
      return auth.defaultLandingRoute
    }
    return true
  }
  if (!auth.isAuthenticated) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (auth.mustChangePassword && !to.meta.allowMustChangePassword) {
    return { path: '/change-password', query: { redirect: to.fullPath } }
  }
  if (auth.isGuest && !to.meta.allowGuest) {
    return '/inventory'
  }
  return true
})

export default router
