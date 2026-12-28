import { defineStore } from 'pinia'
import api from '../services/api'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: JSON.parse(localStorage.getItem('dmse_user') || 'null'),
    access: localStorage.getItem('dmse_access') || '',
    refresh: localStorage.getItem('dmse_refresh') || '',
    unreadCount: 0,
    queueCounts: {
      pendingReview: 0,
      pendingControlled: 0,
      activeOffShelf: 0
    }
  }),
  getters: {
    isAuthenticated: (s) => Boolean(s.access && s.user),
    isGuest: (s) => Boolean(s.user?.is_guest || s.user?.roles?.global_roles?.includes('guest')),
    mustChangePassword: (s) => Boolean(!s.user?.is_guest && s.user?.must_change_password),
    isSysAdmin: (s) => Boolean(!s.user?.is_guest && (s.user?.is_sys_admin || s.user?.roles?.global_roles?.includes('sys_admin'))),
    isChemist: (s) => Boolean(!s.user?.is_guest && s.user?.is_chemist),
    isAcademicStaff: (s) => Boolean(!s.user?.is_guest && s.user?.is_academic_staff),
    isStudent: (s) => Boolean(!s.user?.is_guest && s.user?.is_student),
    labRoles: (s) => (s.user?.is_guest ? [] : (s.user?.roles?.lab_roles || [])),
    isTechnicalOfficer: (s) => !s.user?.is_guest && (s.user?.roles?.lab_roles || []).some((r) => r.role === 'technical_officer'),
    isLabAttendant: (s) => !s.user?.is_guest && (s.user?.roles?.lab_roles || []).some((r) => r.role === 'lab_attendant'),
    isPureStudent() {
      if (this.isGuest) return false
      return (
        this.isStudent &&
        !this.isSysAdmin &&
        !this.isChemist &&
        !this.isAcademicStaff &&
        !this.isTechnicalOfficer &&
        !this.isLabAttendant
      )
    },
    defaultLandingRoute() {
      if (this.isGuest) return '/inventory'
      if (this.isPureStudent) return '/scan'
      return '/dashboard'
    },
    canReviewLogs() {
      return this.isSysAdmin || this.isChemist || this.isTechnicalOfficer || this.isLabAttendant
    },
    canAdjustOrImport() {
      return this.isSysAdmin || this.isChemist || this.isTechnicalOfficer
    },
    canPrintQR() {
      return this.isSysAdmin || this.isChemist || this.isTechnicalOfficer
    },
    canVoidQR() {
      return this.isSysAdmin || this.isChemist
    },
    canConfirmControlled() {
      return this.isSysAdmin || this.isChemist
    },
    canManageCatalogue() {
      return this.isSysAdmin || this.isChemist
    },
    canExportInventory() {
      return this.isSysAdmin || this.isChemist || this.isAcademicStaff || this.isTechnicalOfficer
    },
    canProvisionStudents() {
      return this.isSysAdmin || this.isTechnicalOfficer
    },
    canViewDashboard() {
      return !this.isGuest && (this.isSysAdmin || this.isChemist || this.isAcademicStaff || this.isTechnicalOfficer || this.isLabAttendant)
    },
    canSubmitUsage() {
      return !this.isGuest && (this.isSysAdmin || this.isStudent || this.isChemist || this.labRoles.length > 0)
    }
  },
  actions: {
    async login(username, password) {
      const { data } = await api.post('/auth/login/', { username, password })
      this.access = data.access
      this.refresh = data.refresh
      this.user = data.user
      localStorage.setItem('dmse_access', data.access)
      localStorage.setItem('dmse_refresh', data.refresh)
      localStorage.setItem('dmse_user', JSON.stringify(data.user))
      if (!data.user.must_change_password) {
        await Promise.all([this.fetchUnreadCount(), this.fetchQueueCounts()])
      }
      return data.user
    },
    async loginAsGuest() {
      const { data } = await api.post('/auth/guest/')
      this.access = data.access
      this.refresh = ''
      this.user = data.user
      this.unreadCount = 0
      this.queueCounts = { pendingReview: 0, pendingControlled: 0, activeOffShelf: 0 }
      localStorage.setItem('dmse_access', data.access)
      localStorage.removeItem('dmse_refresh')
      localStorage.setItem('dmse_user', JSON.stringify(data.user))
      return data.user
    },
    async fetchMe() {
      const { data } = await api.get('/auth/me/')
      this.user = data
      localStorage.setItem('dmse_user', JSON.stringify(data))
      return data
    },
    async changePassword(oldPassword, newPassword) {
      await api.post('/auth/change-password/', {
        old_password: oldPassword,
        new_password: newPassword
      })
      await this.fetchMe()
    },
    async fetchUnreadCount() {
      if (!this.access || this.mustChangePassword || this.isGuest) return
      try {
        const { data } = await api.get('/notifications/unread-count/')
        this.unreadCount = data.unread_count || 0
      } catch {
        // ignore transient failures
      }
    },
    async fetchQueueCounts() {
      if (!this.access || this.mustChangePassword || this.isGuest) return
      try {
        const reqs = [api.get('/container-checkouts/', { params: { status: 'checked_out', page_size: 1 } })]
        if (this.canReviewLogs) {
          reqs.push(api.get('/usage-logs/', { params: { status: 'submitted', page_size: 1 } }))
        }
        if (this.canConfirmControlled) {
          reqs.push(api.get('/usage-logs/', { params: { status: 'pending_chemist', page_size: 1 } }))
          reqs.push(api.get('/container-checkouts/', { params: { status: 'pending_chemist', page_size: 1 } }))
        }
        const res = await Promise.all(reqs)
        this.queueCounts.activeOffShelf = res[0]?.data?.count ?? 0
        let idx = 1
        if (this.canReviewLogs) {
          this.queueCounts.pendingReview = res[idx++]?.data?.count ?? 0
        }
        if (this.canConfirmControlled) {
          const logCnt = res[idx++]?.data?.count ?? 0
          const chkCnt = res[idx++]?.data?.count ?? 0
          this.queueCounts.pendingControlled = logCnt + chkCnt
        }
      } catch {
        // ignore transient failures
      }
    },
    logout() {
      this.user = null
      this.access = ''
      this.refresh = ''
      this.unreadCount = 0
      this.queueCounts = { pendingReview: 0, pendingControlled: 0, activeOffShelf: 0 }
      localStorage.removeItem('dmse_access')
      localStorage.removeItem('dmse_refresh')
      localStorage.removeItem('dmse_user')
    }
  }
})
