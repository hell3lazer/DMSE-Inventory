<template>
  <q-page class="q-pa-md">
    <div class="dmse-page-header">
      <div>
        <div class="text-h5 dmse-section-heading">
          {{ auth.isSysAdmin ? 'Users, Roles & Provisioning' : 'Users & Student Provisioning' }}
        </div>
        <div class="text-caption q-mt-xs" style="color: var(--muted)">
          {{
            auth.isSysAdmin
              ? 'Create single or bulk accounts across all roles, edit permissions and status, and inspect account audit history.'
              : 'Create student accounts with random passwords, print login slips, unlock accounts, or reset credentials.'
          }}
        </div>
      </div>
      <div class="row q-gutter-sm">
        <template v-if="auth.isSysAdmin">
          <q-btn class="dmse-gradient-btn" icon="person_add" label="Create Account" @click="openCreateDialog" />
          <q-btn color="secondary" icon="group_add" label="Bulk Import" @click="openBulkAccountsDialog" />
          <q-btn outline color="primary" icon="history" label="Audit Log" @click="openGlobalAudit" />
        </template>
        <template v-else>
          <q-btn color="primary" icon="person_add" label="Provision Student" @click="studentDialog = true" />
          <q-btn color="secondary" icon="upload_file" label="Bulk CSV Import" @click="bulkStudentDialog = true" />
        </template>
      </div>
    </div>

    <!-- Temporary Credentials Banner -->
    <q-banner v-if="createdCredentials.length" class="bg-blue-1 text-primary q-mb-md rounded-borders">
      <div class="row items-center justify-between q-gutter-sm">
        <div>
          <strong>{{ createdCredentials.length }} temporary credential(s) generated.</strong>
          Save or print them now — passwords are not stored in plaintext.
        </div>
        <div class="row q-gutter-xs">
          <q-btn color="primary" icon="picture_as_pdf" label="Download Credential Slips PDF" @click="downloadSlipsPdf" />
          <q-btn flat dense icon="close" @click="createdCredentials = []" />
        </div>
      </div>
      <q-list dense class="q-mt-sm bg-white rounded-borders text-dark">
        <q-item v-for="c in createdCredentials" :key="c.username">
          <q-item-section>
            <div>
              <strong>{{ c.full_name }}</strong>
              <span v-if="c.student_or_staff_id"> ({{ c.student_or_staff_id }})</span>
              — Username: <strong>{{ c.username }}</strong> · Temp Password:
              <code>{{ c.temporary_password }}</code>
            </div>
            <div v-if="c.roles?.length" class="text-caption text-grey-7">
              Roles: {{ c.roles.join(', ') }}
            </div>
          </q-item-section>
        </q-item>
      </q-list>
    </q-banner>

    <!-- Search & Filter Bar -->
    <div class="row items-center justify-between q-col-gutter-sm q-mb-md">
      <div class="col-12 col-md-auto">
        <q-tabs
          v-model="filterTab"
          dense
          align="left"
          active-color="accent"
          indicator-color="accent"
          no-caps
        >
          <q-tab name="all" label="All" />
          <q-tab v-if="auth.isSysAdmin" name="staff" label="Staff & Admins" />
          <q-tab name="students" label="Students" />
          <q-tab name="issues" label="Locked / Inactive" />
        </q-tabs>
      </div>
      <div class="col-12 col-md-auto row q-gutter-sm items-center">
        <q-btn
          v-if="auth.isSysAdmin && selectedUsers.length > 0"
          color="negative"
          icon="delete_sweep"
          :label="`Delete Selected (${selectedUsers.length})`"
          @click="bulkDeleteOpen = true"
        />
        <q-input
          v-model="searchQuery"
          outlined
          dense
          clearable
          debounce="250"
          placeholder="Search username, name, email, ID..."
          style="min-width: 240px"
        >
          <template v-slot:prepend><q-icon name="search" /></template>
        </q-input>
        <VisualizerSortBar :options="userSortOpts" v-model:sort-by="userPag.sortBy" v-model:descending="userPag.descending" />
      </div>
    </div>

    <!-- Users Table -->
    <q-table
      :rows="filteredUsers"
      :columns="columns"
      row-key="id"
      :loading="loading"
      :selection="auth.isSysAdmin ? 'multiple' : 'none'"
      v-model:selected="selectedUsers"
      :grid="$q.screen.lt.md"
      v-model:pagination="userPag"
      flat
      class="dmse-table"
    >
      <template v-slot:body-cell-username="props">
        <q-td :props="props">
          <div class="text-weight-bold">{{ props.row.username }}</div>
          <div class="text-caption" style="color: var(--muted)">{{ props.row.department || 'DMSE' }}</div>
        </q-td>
      </template>

      <template v-slot:body-cell-status="props">
        <q-td :props="props">
          <q-chip v-if="!props.row.is_active" dense size="sm" color="grey-8" text-color="white" icon="block">
            Inactive
          </q-chip>
          <q-chip v-else-if="props.row.is_locked_by_admin" dense size="sm" color="negative" text-color="white" icon="lock">
            Admin Locked
          </q-chip>
          <q-chip v-else-if="props.row.is_locked" dense size="sm" color="warning" text-color="black" icon="lock_clock">
            Temp Locked
          </q-chip>
          <q-chip v-else dense size="sm" color="positive" text-color="white">
            Active
          </q-chip>
          <q-chip v-if="props.row.must_change_password" dense size="sm" outline color="secondary">
            PW Reset Due
          </q-chip>
        </q-td>
      </template>

      <template v-slot:body-cell-roles="props">
        <q-td :props="props">
          <q-chip
            v-for="r in props.row.roles.global_roles"
            :key="r"
            dense
            size="sm"
            :color="r === 'sys_admin' ? 'accent' : 'primary'"
            text-color="white"
          >
            {{ formatRole(r) }}
          </q-chip>
          <q-chip
            v-for="lr in props.row.roles.lab_roles"
            :key="lr.id"
            dense
            size="sm"
            color="teal"
            text-color="white"
          >
            {{ lr.lab_code }}: {{ formatRole(lr.role) }}
          </q-chip>
        </q-td>
      </template>

      <template v-slot:body-cell-actions="props">
        <q-td :props="props" class="q-gutter-xs no-wrap">
          <q-btn
            v-if="auth.isSysAdmin"
            size="sm"
            flat
            round
            dense
            color="primary"
            icon="edit"
            title="Edit Account"
            @click="openEditDialog(props.row)"
          />
          <q-btn
            v-if="auth.isSysAdmin"
            size="sm"
            flat
            round
            dense
            color="secondary"
            icon="history"
            title="Audit History"
            @click="openUserAudit(props.row)"
          />
          <q-btn
            v-if="props.row.is_locked || props.row.is_locked_by_admin || props.row.failed_login_attempts > 0"
            size="sm"
            color="positive"
            dense
            icon="lock_open"
            label="Unlock"
            class="q-px-sm"
            @click="unlockUser(props.row)"
          />
          <q-btn
            size="sm"
            outline
            dense
            color="warning"
            text-color="black"
            label="Reset PW"
            class="q-px-sm"
            @click="resetPw(props.row)"
          />
          <q-btn
            v-if="auth.isSysAdmin && props.row.id !== auth.user?.id"
            size="sm"
            flat
            round
            dense
            color="negative"
            icon="delete_outline"
            title="Delete Account"
            @click="confirmDelete(props.row)"
          />
        </q-td>
      </template>
    </q-table>

    <!-- SYSADMIN: CREATE ACCOUNT (ALL ROLES) -->
    <q-dialog v-model="createDialog" persistent>
      <q-card class="dmse-card" style="width: 100%; max-width: 580px">
        <q-card-section class="row items-center justify-between">
          <div>
            <div class="text-h6 text-weight-bold">Create Account</div>
            <div class="text-caption" style="color: var(--muted)">
              Provision any single or multi-role staff, admin, or student account.
            </div>
          </div>
          <q-btn flat round dense icon="close" v-close-popup />
        </q-card-section>
        <q-separator />

        <q-card-section class="scroll" style="max-height: 70vh">
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="row q-col-gutter-sm">
              <div class="col-12 col-sm-6">
                <q-input v-model="createForm.full_name" outlined dense label="Full Name *" />
              </div>
              <div class="col-12 col-sm-6">
                <q-input v-model="createForm.email" type="email" outlined dense label="Email Address *" />
              </div>
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Auto-Generated (Optional Override)</div>
            <q-input v-model="createForm.username" outlined dense label="Username (auto-generated if blank)" />
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Profile Details</div>
            <div class="row q-col-gutter-sm">
              <div class="col-12 col-sm-4">
                <q-input v-model="createForm.student_or_staff_id" outlined dense label="Staff / Student ID" />
              </div>
              <div class="col-12 col-sm-4">
                <q-input v-model="createForm.phone" outlined dense label="Phone" />
              </div>
              <div class="col-12 col-sm-4">
                <q-input v-model="createForm.department" outlined dense label="Department" />
              </div>
            </div>
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Global Roles</div>
          <div class="row q-col-gutter-xs">
            <q-checkbox v-model="createForm.is_sys_admin" label="System Administrator" dense class="col-12 col-sm-6" />
            <q-checkbox v-model="createForm.is_chemist" label="Chemist" dense class="col-12 col-sm-6" />
            <q-checkbox v-model="createForm.is_academic_staff" label="Academic Staff" dense class="col-12 col-sm-6" />
            <q-checkbox v-model="createForm.is_student" label="Student" dense class="col-12 col-sm-6" />
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Per-Lab Roles</div>
          <div class="row q-col-gutter-sm items-center">
            <div class="col-12 col-sm-5">
              <q-select
                v-model="newLabRole.lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                emit-value
                map-options
                outlined
                dense
                label="Lab"
              />
            </div>
            <div class="col-8 col-sm-5">
              <q-select
                v-model="newLabRole.role"
                :options="labRoleOptions"
                emit-value
                map-options
                outlined
                dense
                label="Role"
              />
            </div>
            <div class="col-4 col-sm-2">
              <q-btn outline color="primary" icon="add" label="Add" class="full-width" @click="addLabRoleToForm(createForm)" />
            </div>
          </div>
          <div class="q-gutter-xs q-mt-xs">
            <q-chip
              v-for="(lr, idx) in createForm.lab_roles_input"
              :key="`${lr.lab}-${lr.role}`"
              removable
              color="teal"
              text-color="white"
              dense
              @remove="createForm.lab_roles_input.splice(idx, 1)"
            >
              {{ labCodeById(lr.lab) }}: {{ formatRole(lr.role) }}
            </q-chip>
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Password Setup</div>
          <q-option-group
            v-model="createPasswordMode"
            :options="[
              { label: 'Auto-generate temporary password & Credential Slip (recommended)', value: 'auto' },
              { label: 'Set manual initial password', value: 'manual' }
            ]"
            dense
          />
          <template v-if="createPasswordMode === 'manual'">
            <q-input
              v-model="createForm.password"
              :type="showCreatePw ? 'text' : 'password'"
              outlined
              dense
              label="Initial Password (min 10 characters)"
              class="q-mt-xs"
            >
              <template v-slot:append>
                <q-icon :name="showCreatePw ? 'visibility_off' : 'visibility'" class="cursor-pointer" @click="showCreatePw = !showCreatePw" />
              </template>
            </q-input>
            <q-checkbox v-model="createForm.must_change_password" label="Require password change on first login" dense />
          </template>
        </q-card-section>

        <q-separator />
        <q-card-actions align="right" class="q-pa-md">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Create Account" :loading="savingCreate" @click="submitCreateAccount" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- SYSADMIN: BULK MULTI-ROLE IMPORT -->
    <q-dialog v-model="bulkAccountsDialog" persistent>
      <q-card class="dmse-card" style="width: 100%; max-width: 720px">
        <q-card-section class="row items-center justify-between">
          <div>
            <div class="text-h6 text-weight-bold">Bulk Import Accounts (All Roles)</div>
            <div class="text-caption" style="color: var(--muted)">
              Upload a CSV or Excel workbook containing staff, chemists, TOs, lab attendants, admins, or students.
            </div>
          </div>
          <q-btn flat round dense icon="close" v-close-popup />
        </q-card-section>
        <q-separator />

        <q-card-section class="q-gutter-sm scroll" style="max-height: 70vh">
          <div class="row q-gutter-xs q-mb-xs">
            <q-btn outline size="sm" color="primary" icon="download" label=".xlsx Template" @click="downloadBulkTemplate('xlsx')" />
            <q-btn outline size="sm" color="secondary" icon="download" label=".csv Template" @click="downloadBulkTemplate('csv')" />
          </div>
          <div class="q-gutter-y-xs">
            <div class="row items-center q-gutter-xs">
              <span class="text-caption text-weight-bold text-negative" style="min-width: 112px">Required *:</span>
              <q-badge color="red-1" text-color="negative" class="q-px-xs">full_name</q-badge>
              <q-badge color="red-1" text-color="negative" class="q-px-xs">email</q-badge>
            </div>
            <div class="row items-center q-gutter-xs">
              <span class="text-caption text-weight-bold text-primary" style="min-width: 112px">Auto-Generated:</span>
              <q-badge color="indigo-1" text-color="primary" class="q-px-xs">username</q-badge>
            </div>
            <div class="row items-center q-gutter-xs">
              <span class="text-caption text-weight-bold" style="min-width: 112px; color: var(--muted)">Optional:</span>
              <q-badge v-for="col in ['student_or_staff_id', 'phone', 'department', 'is_student', 'is_chemist', 'is_academic_staff', 'is_sys_admin', 'lab_roles']" :key="col" color="grey-2" text-color="grey-8" class="q-px-xs">{{ col }}</q-badge>
            </div>
            <div class="text-caption" style="color: var(--muted)">
              <code>lab_roles</code> format: <code>LAB-A:technical_officer;LAB-B:lab_attendant</code>
            </div>
          </div>
          <q-file v-model="bulkAccountsFile" outlined dense clearable accept=".csv,.xlsx,.xlsm" label="Select .xlsx or .csv file">
            <template v-slot:prepend><q-icon name="upload_file" /></template>
          </q-file>

          <div class="row q-gutter-sm">
            <q-btn color="secondary" label="Dry-Run Preview" :disable="!bulkAccountsFile" :loading="bulkLoading" @click="runBulkAccounts(true)" />
            <q-btn class="dmse-gradient-btn" label="Create Accounts" :disable="!bulkAccountsFile" :loading="bulkLoading" @click="runBulkAccounts(false)" />
          </div>

          <template v-if="bulkResult">
            <q-separator class="q-my-sm" />
            <div class="text-subtitle2 text-weight-bold">
              {{ bulkResult.dry_run ? 'Dry-Run Preview' : 'Import Summary' }} —
              Valid: {{ bulkResult.valid_count || 0 }} |
              Created: {{ bulkResult.created_count || 0 }} |
              Errors: {{ bulkResult.error_count || 0 }}
            </div>
            <div v-if="bulkResult.errors?.length">
              <q-banner v-for="(err, idx) in bulkResult.errors" :key="idx" dense class="bg-red-1 text-negative q-mb-xs rounded-borders">
                Row {{ err.row }}: {{ err.error }}
              </q-banner>
            </div>
            <q-table
              v-if="bulkResult.preview?.length"
              :rows="bulkResult.preview"
              :columns="bulkPreviewColumns"
              row-key="row"
              dense
              flat
              class="dmse-table"
            />
          </template>
        </q-card-section>

        <q-separator />
        <q-card-actions align="right">
          <q-btn flat label="Close" v-close-popup />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- SYSADMIN: EDIT ACCOUNT -->
    <q-dialog v-model="editDialog" persistent>
      <q-card class="dmse-card" style="width: 100%; max-width: 580px">
        <q-card-section class="row items-center justify-between">
          <div>
            <div class="text-h6 text-weight-bold">Edit Account: {{ editTarget?.username }}</div>
            <div class="text-caption" style="color: var(--muted)">
              Changes are recorded in the Account Audit Log.
            </div>
          </div>
          <q-btn flat round dense icon="close" v-close-popup />
        </q-card-section>
        <q-separator />

        <q-card-section class="q-gutter-sm scroll" style="max-height: 70vh">
          <div class="row q-col-gutter-sm">
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.username" outlined dense label="Username *" />
            </div>
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.email" type="email" outlined dense label="Email *" />
            </div>
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.first_name" outlined dense label="First Name" />
            </div>
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.last_name" outlined dense label="Last Name" />
            </div>
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.student_or_staff_id" outlined dense label="Staff / Student ID" />
            </div>
            <div class="col-12 col-sm-6">
              <q-input v-model="editForm.phone" outlined dense label="Phone" />
            </div>
            <div class="col-12">
              <q-input v-model="editForm.department" outlined dense label="Department" />
            </div>
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Account Status</div>
          <div class="row q-col-gutter-sm">
            <div class="col-12 col-sm-4">
              <q-toggle v-model="editForm.is_active" label="Active" :disable="isEditingSelf" color="positive" />
              <q-tooltip v-if="isEditingSelf">You cannot deactivate your own account</q-tooltip>
            </div>
            <div class="col-12 col-sm-4">
              <q-toggle v-model="editForm.is_locked_by_admin" label="Admin Locked" :disable="isEditingSelf" color="negative" />
              <q-tooltip v-if="isEditingSelf">You cannot lock your own account</q-tooltip>
            </div>
            <div class="col-12 col-sm-4">
              <q-toggle v-model="editForm.must_change_password" label="PW Change Due" color="secondary" />
            </div>
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Global Roles</div>
          <div class="row q-col-gutter-xs">
            <div class="col-12 col-sm-6">
              <q-checkbox
                v-model="editForm.is_sys_admin"
                label="System Administrator"
                dense
                :disable="isEditingSelf && !editTarget?.is_superuser"
              />
              <q-tooltip v-if="isEditingSelf">You cannot remove your own SysAdmin role</q-tooltip>
            </div>
            <q-checkbox v-model="editForm.is_chemist" label="Chemist" dense class="col-12 col-sm-6" />
            <q-checkbox v-model="editForm.is_academic_staff" label="Academic Staff" dense class="col-12 col-sm-6" />
            <q-checkbox v-model="editForm.is_student" label="Student" dense class="col-12 col-sm-6" />
          </div>

          <q-separator class="q-my-sm" />
          <div class="text-subtitle2 text-weight-bold">Per-Lab Roles</div>
          <div class="row q-col-gutter-sm items-center">
            <div class="col-12 col-sm-5">
              <q-select
                v-model="newLabRole.lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                emit-value
                map-options
                outlined
                dense
                label="Lab"
              />
            </div>
            <div class="col-8 col-sm-5">
              <q-select
                v-model="newLabRole.role"
                :options="labRoleOptions"
                emit-value
                map-options
                outlined
                dense
                label="Role"
              />
            </div>
            <div class="col-4 col-sm-2">
              <q-btn outline color="primary" icon="add" label="Add" class="full-width" @click="addLabRoleToForm(editForm)" />
            </div>
          </div>
          <div class="q-gutter-xs q-mt-xs">
            <q-chip
              v-for="(lr, idx) in editForm.lab_roles_input"
              :key="`${lr.lab}-${lr.role}`"
              removable
              color="teal"
              text-color="white"
              dense
              @remove="editForm.lab_roles_input.splice(idx, 1)"
            >
              {{ labCodeById(lr.lab) }}: {{ formatRole(lr.role) }}
            </q-chip>
          </div>
        </q-card-section>

        <q-separator />
        <q-card-actions align="right" class="q-pa-md">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Save Changes" :loading="savingEdit" @click="submitEditAccount" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- SYSADMIN: AUDIT HISTORY DIALOG -->
    <q-dialog v-model="auditDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 780px">
        <q-card-section class="row items-center justify-between">
          <div>
            <div class="text-h6 text-weight-bold">{{ auditTitle }}</div>
            <div class="text-caption" style="color: var(--muted)">
              Immutable log of account creations, edits, role/status updates, unlocks, and password resets.
            </div>
          </div>
          <q-btn flat round dense icon="close" v-close-popup />
        </q-card-section>
        <q-separator />
        <q-card-section class="scroll" style="max-height: 68vh">
          <div v-if="!auditUserTarget" class="row q-col-gutter-sm q-mb-sm">
            <div class="col-12 col-sm-7">
              <q-input v-model="auditSearch" outlined dense clearable debounce="250" placeholder="Filter by username or summary..." @update:model-value="loadGlobalAudit" />
            </div>
            <div class="col-12 col-sm-5">
              <q-select
                v-model="auditActionFilter"
                :options="auditActionOptions"
                clearable
                outlined
                dense
                emit-value
                map-options
                label="Action"
                @update:model-value="loadGlobalAudit"
              />
            </div>
          </div>

          <q-inner-loading :showing="auditLoading" />
          <div v-if="!auditLoading && auditLogs.length === 0" class="text-center q-pa-lg text-grey-6">
            No audit events recorded yet.
          </div>
          <q-list separator v-else>
            <q-item v-for="log in auditLogs" :key="log.id" class="q-py-sm">
              <q-item-section>
                <div class="row items-center q-gutter-xs">
                  <q-badge :color="auditBadgeColor(log.action)">{{ log.action }}</q-badge>
                  <strong>{{ log.target_username }}</strong>
                  <span class="text-caption" style="color: var(--muted)">by {{ log.actor_username }} · {{ formatDateTime(log.created_at) }} · {{ log.source }}</span>
                </div>
                <div class="text-body2 q-mt-xs">{{ log.summary }}</div>
                <div v-if="log.changes && Object.keys(log.changes).length" class="q-mt-xs q-gutter-xs">
                  <q-chip
                    v-for="(diff, field) in log.changes"
                    :key="field"
                    dense
                    size="sm"
                    outline
                    color="primary"
                  >
                    {{ field }}: {{ formatVal(diff.from) }} → {{ formatVal(diff.to) }}
                  </q-chip>
                </div>
              </q-item-section>
            </q-item>
          </q-list>
        </q-card-section>
        <q-separator />
        <q-card-actions align="right">
          <q-btn flat label="Close" v-close-popup />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- TECHNICAL OFFICER: STUDENT PROVISIONING DIALOGS -->
    <q-dialog v-model="studentDialog">
      <q-card class="dmse-card" style="min-width: 360px">
        <q-card-section class="text-h6 text-weight-bold">Provision Student Account</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <q-input v-model="studForm.full_name" outlined dense label="Full Name *" />
              <q-input v-model="studForm.email" type="email" outlined dense label="Email *" />
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <q-input v-model="studForm.student_or_staff_id" outlined dense label="Student ID" />
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create with Random Password" @click="provisionSingleStudent" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="bulkStudentDialog">
      <q-card class="dmse-card" style="min-width: 380px">
        <q-card-section class="text-h6 text-weight-bold">Bulk Provision Students (CSV)</q-card-section>
        <q-card-section class="q-gutter-sm">
          <div class="row items-center q-gutter-xs">
            <span class="text-caption text-weight-bold text-negative">Required *:</span>
            <q-badge color="red-1" text-color="negative" class="q-px-xs">name</q-badge>
            <q-badge color="red-1" text-color="negative" class="q-px-xs">email</q-badge>
            <span class="text-caption text-weight-bold q-ml-sm" style="color: var(--muted)">Optional:</span>
            <q-badge color="grey-2" text-color="grey-8" class="q-px-xs">student_id</q-badge>
          </div>
          <q-file v-model="csvFile" outlined dense label="Select CSV file" accept=".csv" />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Create Accounts" :disable="!csvFile" @click="provisionBulkStudents" />
        </q-card-actions>
      </q-card>
    </q-dialog>
    <BulkDeleteDialog
      v-model="bulkDeleteOpen"
      entity="users"
      entity-label="account(s)"
      :items="selectedUsers"
      @deleted="onBulkDeleted"
    />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const selectedUsers = ref([])
const bulkDeleteOpen = ref(false)

const userPag = ref({ sortBy: 'username', descending: false, rowsPerPage: 25 })
const userSortOpts = [
  { label: 'Username', value: 'username' },
  { label: 'Name', value: 'full_name' },
  { label: 'ID', value: 'student_or_staff_id' },
  { label: 'Email', value: 'email' }
]

const users = ref([])
const labs = ref([])
const loading = ref(false)
const createdCredentials = ref([])
const filterTab = ref('all')
const searchQuery = ref('')

// Create (SysAdmin)
const createDialog = ref(false)
const savingCreate = ref(false)
const createPasswordMode = ref('auto')
const showCreatePw = ref(false)
const createForm = ref({
  full_name: '',
  email: '',
  username: '',
  student_or_staff_id: '',
  phone: '',
  department: 'DMSE',
  is_sys_admin: false,
  is_chemist: false,
  is_academic_staff: false,
  is_student: false,
  password: '',
  must_change_password: true,
  lab_roles_input: []
})

// Bulk multi-role (SysAdmin)
const bulkAccountsDialog = ref(false)
const bulkAccountsFile = ref(null)
const bulkLoading = ref(false)
const bulkResult = ref(null)

// Edit (SysAdmin)
const editDialog = ref(false)
const editTarget = ref(null)
const savingEdit = ref(false)
const editForm = ref({
  username: '',
  email: '',
  first_name: '',
  last_name: '',
  student_or_staff_id: '',
  phone: '',
  department: 'DMSE',
  is_active: true,
  is_locked_by_admin: false,
  must_change_password: false,
  is_sys_admin: false,
  is_chemist: false,
  is_academic_staff: false,
  is_student: false,
  lab_roles_input: []
})

// Shared lab role picker
const newLabRole = ref({ lab: null, role: 'technical_officer' })
const labRoleOptions = [
  { label: 'Technical Officer', value: 'technical_officer' },
  { label: 'Lab Attendant', value: 'lab_attendant' }
]

// Audit log dialog
const auditDialog = ref(false)
const auditUserTarget = ref(null)
const auditLogs = ref([])
const auditLoading = ref(false)
const auditSearch = ref('')
const auditActionFilter = ref(null)
const auditActionOptions = [
  { label: 'Created', value: 'created' },
  { label: 'Updated', value: 'updated' },
  { label: 'Roles Changed', value: 'roles_changed' },
  { label: 'Status Changed', value: 'status_changed' },
  { label: 'Unlocked', value: 'unlocked' },
  { label: 'Password Reset', value: 'password_reset' },
  { label: 'Deleted', value: 'deleted' }
]

// TO Student provisioning
const studentDialog = ref(false)
const studForm = ref({ full_name: '', email: '', student_or_staff_id: '' })
const bulkStudentDialog = ref(false)
const csvFile = ref(null)

const columns = [
  { name: 'username', label: 'Username', field: 'username', align: 'left', sortable: true },
  { name: 'full_name', label: 'Name', field: 'full_name', align: 'left', sortable: true },
  { name: 'student_or_staff_id', label: 'ID', field: (r) => r.student_or_staff_id || '—', align: 'left' },
  { name: 'email', label: 'Email', field: 'email', align: 'left' },
  { name: 'status', label: 'Status', align: 'left' },
  { name: 'roles', label: 'Roles', align: 'left' },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const bulkPreviewColumns = [
  { name: 'row', label: 'Row', field: 'row', align: 'left' },
  { name: 'full_name', label: 'Name', field: 'full_name', align: 'left' },
  { name: 'email', label: 'Email', field: 'email', align: 'left' },
  { name: 'username', label: 'Username', field: 'username', align: 'left' },
  { name: 'roles', label: 'Roles', field: 'roles', align: 'left' }
]

const isEditingSelf = computed(() => Boolean(editTarget.value && editTarget.value.id === auth.user?.id))
const auditTitle = computed(() => auditUserTarget.value ? `Audit History: ${auditUserTarget.value.username}` : 'Account Audit Log')

const filteredUsers = computed(() => {
  const q = (searchQuery.value || '').trim().toLowerCase()
  return users.value.filter((u) => {
    const isStaff = u.is_sys_admin || u.is_chemist || u.is_academic_staff || (u.roles?.lab_roles?.length || 0) > 0
    if (filterTab.value === 'staff' && !isStaff) return false
    if (filterTab.value === 'students' && !u.is_student) return false
    if (filterTab.value === 'issues' && u.is_active && !u.is_locked && !u.is_locked_by_admin) return false
    if (!q) return true
    return [u.username, u.full_name, u.email, u.student_or_staff_id, u.department]
      .filter(Boolean)
      .some((v) => String(v).toLowerCase().includes(q))
  })
})

function formatRole(r) {
  return {
    sys_admin: 'SysAdmin',
    chemist: 'Chemist',
    academic_staff: 'Academic Staff',
    student: 'Student',
    technical_officer: 'TO',
    lab_attendant: 'LA'
  }[r] || r
}

function labCodeById(id) {
  return labs.value.find((l) => l.id === id)?.code || `Lab#${id}`
}

function formatDateTime(iso) {
  if (!iso) return '—'
  return iso.slice(0, 19).replace('T', ' ')
}

function formatVal(v) {
  if (v === null || v === undefined || v === '') return '—'
  if (Array.isArray(v)) return v.length ? v.join(', ') : 'none'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

function auditBadgeColor(action) {
  return {
    created: 'positive',
    updated: 'info',
    roles_changed: 'purple',
    status_changed: 'warning',
    unlocked: 'teal',
    password_reset: 'orange',
    deleted: 'negative'
  }[action] || 'primary'
}

function addLabRoleToForm(form) {
  if (!newLabRole.value.lab || !newLabRole.value.role) return
  const exists = form.lab_roles_input.some(
    (x) => x.lab === newLabRole.value.lab && x.role === newLabRole.value.role
  )
  if (!exists) {
    form.lab_roles_input.push({ lab: newLabRole.value.lab, role: newLabRole.value.role })
  }
}

async function loadUsers() {
  loading.value = true
  try {
    users.value = await fetchAllPages('/users/')
  } finally {
    loading.value = false
  }
}

function onBulkDeleted() {
  selectedUsers.value = []
  loadUsers()
}

async function loadLabs() {
  try {
    labs.value = await fetchAllPages('/labs/')
  } catch {
    labs.value = []
  }
}

// SysAdmin Create
function openCreateDialog() {
  createPasswordMode.value = 'auto'
  newLabRole.value = { lab: labs.value[0]?.id || null, role: 'technical_officer' }
  createForm.value = {
    full_name: '',
    email: '',
    username: '',
    student_or_staff_id: '',
    phone: '',
    department: 'DMSE',
    is_sys_admin: false,
    is_chemist: false,
    is_academic_staff: false,
    is_student: false,
    password: '',
    must_change_password: true,
    lab_roles_input: []
  }
  createDialog.value = true
}

async function submitCreateAccount() {
  savingCreate.value = true
  try {
    const payload = { ...createForm.value }
    if (createPasswordMode.value === 'auto') {
      payload.password = ''
      payload.must_change_password = true
    }
    const { data } = await api.post('/users/', payload)
    if (data.temporary_password) {
      createdCredentials.value = [
        {
          username: data.username,
          full_name: data.full_name,
          student_or_staff_id: data.student_or_staff_id,
          email: data.email,
          roles: [
            ...(data.roles?.global_roles || []),
            ...(data.roles?.lab_roles || []).map((lr) => `${lr.lab_code}:${lr.role}`)
          ],
          temporary_password: data.temporary_password
        }
      ]
    }
    createDialog.value = false
    $q.notify({ type: 'positive', message: `Created account ${data.username}.` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    savingCreate.value = false
  }
}

// SysAdmin Bulk Import
function openBulkAccountsDialog() {
  bulkAccountsFile.value = null
  bulkResult.value = null
  bulkAccountsDialog.value = true
}

async function downloadBulkTemplate(fmt) {
  try {
    const resp = await api.get('/users/bulk-provision/template/', {
      params: { output: fmt },
      responseType: 'blob'
    })
    const url = URL.createObjectURL(new Blob([resp.data]))
    const a = document.createElement('a')
    a.href = url
    a.download = `dmse_accounts_bulk_template.${fmt}`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function runBulkAccounts(dryRun) {
  bulkLoading.value = true
  try {
    const fd = new FormData()
    fd.append('file', bulkAccountsFile.value)
    const { data } = await api.post(`/users/bulk-provision/?dry_run=${dryRun}`, fd)
    bulkResult.value = data
    if (!dryRun && !data.error_count) {
      createdCredentials.value = data.created || []
      $q.notify({ type: 'positive', message: `Created ${data.created_count} account(s).` })
      loadUsers()
    }
  } catch (err) {
    if (err?.response?.data?.errors) {
      bulkResult.value = err.response.data
    }
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    bulkLoading.value = false
  }
}

// SysAdmin Edit
function openEditDialog(row) {
  editTarget.value = row
  newLabRole.value = { lab: labs.value[0]?.id || null, role: 'technical_officer' }
  editForm.value = {
    username: row.username,
    email: row.email,
    first_name: row.first_name || '',
    last_name: row.last_name || '',
    student_or_staff_id: row.student_or_staff_id || '',
    phone: row.phone || '',
    department: row.department || 'DMSE',
    is_active: Boolean(row.is_active),
    is_locked_by_admin: Boolean(row.is_locked_by_admin),
    must_change_password: Boolean(row.must_change_password),
    is_sys_admin: Boolean(row.is_sys_admin),
    is_chemist: Boolean(row.is_chemist),
    is_academic_staff: Boolean(row.is_academic_staff),
    is_student: Boolean(row.is_student),
    lab_roles_input: (row.roles?.lab_roles || []).map((lr) => ({ lab: lr.lab, role: lr.role }))
  }
  editDialog.value = true
}

async function submitEditAccount() {
  savingEdit.value = true
  try {
    const { data } = await api.patch(`/users/${editTarget.value.id}/`, editForm.value)
    editDialog.value = false
    $q.notify({ type: 'positive', message: `Updated ${data.username}.` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    savingEdit.value = false
  }
}

function confirmDelete(row) {
  $q.dialog({
    title: `Delete ${row.username}?`,
    message: 'This permanently deletes the account. Consider deactivating it instead if you want to preserve login links.',
    cancel: true,
    ok: { label: 'Delete', color: 'negative' }
  }).onOk(async () => {
    try {
      await api.delete(`/users/${row.id}/`)
      $q.notify({ type: 'info', message: `Deleted ${row.username}.` })
      loadUsers()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

// Audit Viewer
async function openGlobalAudit() {
  auditUserTarget.value = null
  auditSearch.value = ''
  auditActionFilter.value = null
  auditDialog.value = true
  await loadGlobalAudit()
}

async function loadGlobalAudit() {
  auditLoading.value = true
  try {
    const { data } = await api.get('/users/audit-logs/', {
      params: {
        search: auditSearch.value || undefined,
        action: auditActionFilter.value || undefined,
        page_size: 100
      }
    })
    auditLogs.value = data.results || data
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    auditLoading.value = false
  }
}

async function openUserAudit(row) {
  auditUserTarget.value = row
  auditDialog.value = true
  auditLoading.value = true
  try {
    const { data } = await api.get(`/users/${row.id}/audit-logs/`)
    auditLogs.value = data
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  } finally {
    auditLoading.value = false
  }
}

// Shared Actions
async function resetPw(row) {
  try {
    const { data } = await api.post(`/users/${row.id}/reset-password/`)
    createdCredentials.value = [data]
    $q.notify({ type: 'info', message: `Password reset for ${row.username}.` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function unlockUser(row) {
  try {
    await api.post(`/users/${row.id}/unlock/`)
    $q.notify({ type: 'positive', message: `Unlocked account ${row.username}.` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function downloadSlipsPdf() {
  try {
    const resp = await api.post('/users/credential-slips/', { credentials: createdCredentials.value }, { responseType: 'blob' })
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'dmse_credential_slips.pdf'
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

// TO Student Provisioning
async function provisionSingleStudent() {
  try {
    const { data } = await api.post('/users/students/provision/', studForm.value)
    createdCredentials.value = [
      {
        username: data.user.username,
        full_name: data.user.full_name,
        student_or_staff_id: data.user.student_or_staff_id,
        email: data.user.email,
        temporary_password: data.temporary_password
      }
    ]
    studentDialog.value = false
    studForm.value = { full_name: '', email: '', student_or_staff_id: '' }
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function provisionBulkStudents() {
  try {
    const fd = new FormData()
    fd.append('file', csvFile.value)
    const { data } = await api.post('/users/students/bulk-import/', fd)
    createdCredentials.value = data.created || []
    bulkStudentDialog.value = false
    csvFile.value = null
    $q.notify({ type: 'positive', message: `Provisioned ${data.created_count} student(s).` })
    loadUsers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

onMounted(() => {
  loadUsers()
  loadLabs()
})
</script>
