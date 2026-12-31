<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="Containers & Stock"
      subtitle="Physical chemical bottles, pre-printed unassigned QR stickers, live whereabouts, and manufacturer SKUs."
      v-model:search="search"
      placeholder="Search container code, chemical name, CAS number, or manufacturer SKU…"
      :has-active-filters="Boolean(statusFilter || labFilter || search)"
      @update:search="loadContainers"
      @clear-filters="clearFilters"
    >
      <template v-slot:actions>
        <q-btn v-if="auth.canReviewLogs" class="dmse-gradient-btn" icon="add" label="Receive Bottle" @click="openReceive" />
        <q-btn
          v-if="auth.canPrintQR && selected.length > 0"
          color="secondary"
          icon="print"
          :label="`Print QR (${selected.length})`"
          @click="printDialog = true"
        />
        <q-btn
          v-if="auth.canAdjustOrImport && selected.length > 0"
          color="negative"
          icon="delete_sweep"
          :label="`Delete (${selected.length})`"
          @click="bulkDeleteOpen = true"
        />
        <q-btn
          v-else-if="auth.canPrintQR && selected.length === 0"
          outline
          color="secondary"
          icon="qr_code_2"
          label="QR Studio"
          to="/qr-labels"
        />
      </template>

      <template v-slot:filters>
        <q-select
          v-model="statusFilter"
          :options="[
            { label: 'All Statuses', value: null },
            { label: 'Active', value: 'active' },
            { label: 'Unassigned QR', value: 'unassigned' },
            { label: 'Quarantined', value: 'quarantined' },
            { label: 'Empty', value: 'empty' },
            { label: 'Disposed', value: 'disposed' }
          ]"
          emit-value map-options outlined dense
          class="dmse-flights-pill"
          style="min-width: 155px"
          @update:model-value="loadContainers"
        >
          <template v-slot:prepend><q-icon name="filter_list" size="16px" color="accent" /></template>
        </q-select>

        <q-select
          v-model="labFilter"
          :options="labs"
          option-value="id"
          option-label="code"
          emit-value map-options clearable outlined dense
          label="Lab"
          class="dmse-flights-pill"
          style="min-width: 130px"
          @update:model-value="loadContainers"
        >
          <template v-slot:prepend><q-icon name="meeting_room" size="16px" color="primary" /></template>
        </q-select>

        <VisualizerSortBar
          :options="sortOptions"
          v-model:sort-by="sortBy"
          v-model:descending="descending"
        />

        <q-space />
        <div class="text-caption text-weight-medium" style="color: var(--muted)">
          {{ sortedContainers.length }} bottle(s)
        </div>
      </template>
    </FlightsFilterConsole>

    <!-- Selection Header Bar -->
    <div v-if="auth.canPrintQR && sortedContainers.length" class="row items-center justify-between q-px-sm q-mb-sm">
      <q-checkbox
        :model-value="allPageSelected"
        @update:model-value="toggleSelectPage"
        dense
        :label="selected.length ? `${selected.length} selected` : `Select page (${pagedContainers.length})`"
      />
      <q-btn v-if="selected.length" flat dense no-caps size="sm" color="accent" label="Clear selection" @click="selected = []" />
    </div>

    <!-- Loading Skeleton -->
    <div v-if="loading" class="dmse-flights-list q-pa-md">
      <q-skeleton v-for="n in 6" :key="n" type="rect" height="58px" class="q-mb-sm" />
    </div>

    <!-- Empty State -->
    <div v-else-if="!sortedContainers.length" class="dmse-card q-pa-xl text-center">
      <q-icon name="science" size="48px" color="grey-5" />
      <div class="text-h6 q-mt-sm">No matching containers found</div>
      <div class="text-caption q-mb-md" style="color: var(--muted)">Try clearing your search or filters, or receive a new bottle.</div>
      <q-btn v-if="auth.canReviewLogs" class="dmse-gradient-btn" icon="add" label="Receive Bottle" @click="openReceive" />
    </div>

    <!-- Google Flights-style Expandable Results List -->
    <div v-else class="dmse-flights-list">
      <div
        v-for="row in pagedContainers"
        :key="row.id"
        class="dmse-flights-row"
      >
        <div class="dmse-flights-row-head" @click="toggleExpand(row.id)">
          <!-- Selection checkbox -->
          <div @click.stop v-if="auth.canPrintQR">
            <q-checkbox
              :model-value="isSelected(row)"
              @update:model-value="(val) => toggleRowSelection(row, val)"
              dense
            />
          </div>
          <div v-else />

          <!-- Primary Identity: Container Code & Chemical Name -->
          <div class="col" style="min-width: 0">
            <div class="row items-center q-gutter-xs">
              <router-link
                :to="`/q/${row.container_code}`"
                class="text-weight-bolder"
                style="color: var(--brand); font-size: 15px"
                @click.stop
              >
                {{ row.container_code }}
              </router-link>
              <q-badge v-if="row.status === 'unassigned'" color="secondary" outline>UNASSIGNED QR</q-badge>
              <q-badge v-else-if="row.chemical_profile?.is_controlled" color="deep-orange">CONTROLLED</q-badge>
              <q-badge v-if="row.is_expired" color="negative">EXPIRED</q-badge>
            </div>
            <div class="text-body2 ellipsis" style="color: var(--muted)">
              <span v-if="row.status === 'unassigned'">Awaiting chemical assignment</span>
              <span v-else>{{ row.item_name }}</span>
              <span v-if="row.manufacturer_sku" class="q-ml-xs text-caption">
                · Mfr: <code>{{ row.manufacturer_sku }}</code>
              </span>
            </div>
          </div>

          <!-- Location / Whereabouts -->
          <div class="dmse-flights-hide-sm" style="min-width: 0">
            <template v-if="row.active_checkout">
              <q-badge :color="row.active_checkout.is_overdue ? 'negative' : 'warning'" text-color="black">
                {{ row.active_checkout.removal_scope === 'out_of_lab' ? 'Out of Lab' : 'Off-Shelf' }}
                <template v-if="!auth.isGuest && row.active_checkout.username !== 'redacted'">: {{ row.active_checkout.username }}</template>
              </q-badge>
              <div class="text-caption ellipsis" style="color: var(--muted)">
                {{ row.active_checkout.destination_room }} · {{ row.active_checkout.keeping_spot }}
              </div>
            </template>
            <template v-else>
              <div class="text-body2 text-weight-medium ellipsis">
                {{ row.lab_code || 'No Lab' }}
                <span v-if="row.location_name" style="color: var(--muted)"> · {{ row.location_name }}</span>
              </div>
              <div class="text-caption ellipsis" style="color: var(--muted)">
                {{ formatCabinetSpot(row) }}
              </div>
            </template>
          </div>

          <!-- Balance -->
          <div class="text-right" style="min-width: 90px">
            <div class="text-body1 text-weight-bold" style="color: var(--brand)">
              {{ row.status === 'unassigned' ? '—' : `${Number(row.current_quantity)} ${row.unit}` }}
            </div>
            <div class="text-caption" style="color: var(--muted)">
              {{ row.expiry_date || 'No expiry' }}
            </div>
          </div>

          <!-- Status -->
          <div class="dmse-flights-hide-sm">
            <q-badge :color="statusColor(row.status)" class="q-px-sm q-py-xs">{{ row.status }}</q-badge>
          </div>

          <!-- Expand Chevron -->
          <div>
            <q-btn
              flat round dense
              :icon="expandedIds.has(row.id) ? 'expand_less' : 'expand_more'"
              color="grey-7"
            />
          </div>
        </div>

        <!-- Expanded Detail Panel -->
        <q-slide-transition>
          <div v-if="expandedIds.has(row.id)" class="dmse-flights-row-detail">
            <div class="row q-col-gutter-md q-mb-sm">
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Cabinet / Row / Column</div>
                <div class="text-body2">{{ formatCabinetSpot(row) }}</div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">CAS / Formula</div>
                <div class="text-body2">
                  {{ row.chemical_profile?.cas_number || '—' }}
                  <span v-if="row.chemical_profile?.formula"> ({{ row.chemical_profile.formula }})</span>
                </div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Lot / Manufacturer SKU</div>
                <div class="text-body2">{{ row.lot_number || '—' }} · {{ row.manufacturer_sku || '—' }}</div>
              </div>
              <div class="col-6 col-sm-3">
                <div class="text-caption text-weight-bold" style="color: var(--muted)">Supplier / Received</div>
                <div class="text-body2">{{ row.supplier_name || '—' }} · {{ row.received_date || '—' }}</div>
              </div>
              <div class="col-12" v-if="row.chemical_profile?.ghs_pictograms?.length">
                <q-chip
                  v-for="g in row.chemical_profile.ghs_pictograms"
                  :key="g"
                  dense size="sm" color="amber-9" text-color="white" icon="warning"
                >
                  {{ g }}
                </q-chip>
              </div>
              <div class="col-12 text-caption" style="color: var(--muted)" v-if="row.notes">
                <strong>Notes:</strong> {{ row.notes }}
              </div>
            </div>

            <div class="row q-gutter-sm items-center">
              <q-btn size="sm" outline color="primary" icon="open_in_new" label="Open Bottle Card" :to="`/q/${row.container_code}`" />
              <q-btn size="sm" outline color="primary" icon="qr_code_2" label="View / Print QR" @click="openQrPreview(row)" />
              <q-btn
                v-if="auth.canReviewLogs && row.status === 'unassigned'"
                size="sm" color="secondary" icon="link" label="Assign Chemical"
                @click="openAssign(row)"
              />
              <template v-else>
                <q-btn v-if="auth.canReviewLogs" size="sm" outline color="primary" icon="edit" label="Edit" @click="openEdit(row)" />
                <q-btn v-if="auth.canReviewLogs" size="sm" outline color="primary" icon="drive_file_move" label="Move" @click="openTransfer(row)" />
                <q-btn v-if="auth.canAdjustOrImport" size="sm" outline color="secondary" icon="tune" label="Adjust Stock" @click="openAdjust(row)" />
              </template>
              <q-space />
              <q-btn
                v-if="auth.isSysAdmin || auth.isChemist"
                size="sm" flat color="negative" icon="delete_outline" label="Delete"
                @click="deleteContainer(row)"
              />
            </div>
          </div>
        </q-slide-transition>
      </div>
    </div>

    <!-- Pagination Bar -->
    <div v-if="sortedContainers.length > pageSize" class="row justify-center q-mt-md">
      <q-pagination
        v-model="currentPage"
        :max="totalPages"
        :max-pages="7"
        color="accent"
        active-color="primary"
        boundary-numbers
        direction-links
      />
    </div>

    <!-- Receive Bottle Dialog -->
    <q-dialog v-model="receiveDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 520px">
        <q-card-section class="text-h6 text-weight-bold">Receive New Bottle / Container</q-card-section>
        <q-card-section class="scroll" style="max-height: 74vh">
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="recv.item"
                entity="item"
                :options="items"
                option-value="id"
                option-label="name"
                label="Chemical / Item *"
                @created="(it) => items.unshift(it)"
              />
              <InlineCreateSelect
                v-model="recv.lab"
                entity="lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                label="Lab *"
                @created="(l) => labs.push(l)"
              />
              <div class="row q-col-gutter-sm">
                <q-input v-model="recv.initial_quantity" type="number" step="any" min="0.0001" outlined dense label="Initial Quantity *" class="col-7" />
                <q-input v-model="recv.unit" outlined dense label="Unit *" class="col-5" />
              </div>
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Container Code</div>
            <q-input
              v-if="auth.isChemist || auth.isSysAdmin"
              v-model="recv.container_code"
              outlined dense
              label="Container Code (Chemist/SysAdmin override — auto-generated if blank)"
            />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              Container code auto-assigned by system (manual override restricted to Chemist / SysAdmin)
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="recv.location"
                entity="location"
                :options="filteredLocations(recv.lab)"
                :default-lab-id="recv.lab"
                :labs="labs"
                :cabinet-types="cabinetTypes"
                option-value="id"
                :option-label="(l) => `${l.name} (${[l.cabinet, l.row, l.column].filter(Boolean).join('/') || l.code})`"
                label="Storage Location"
                clearable
                @created="(loc) => locations.push(loc)"
              />
              <InlineCreateSelect
                v-model="recv.supplier"
                entity="supplier"
                :options="suppliers"
                option-value="id"
                option-label="name"
                label="Supplier"
                clearable
                @created="(s) => suppliers.push(s)"
              />
              <div class="row q-col-gutter-sm">
                <q-input v-model="recv.lot_number" outlined dense label="Lot Number" class="col-6" />
                <q-input v-model="recv.manufacturer_sku" outlined dense label="Manufacturer SKU" class="col-6" />
              </div>
              <q-input v-model="recv.expiry_date" type="date" outlined dense label="Expiry Date" stack-label />
              <q-input v-model="recv.notes" type="textarea" rows="2" outlined dense label="Notes" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Receive" @click="submitReceive" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- Assign Chemical to Pre-Printed Unassigned QR Dialog -->
    <q-dialog v-model="assignDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 520px">
        <q-card-section>
          <div class="text-h6 text-weight-bold">Assign Chemical to {{ assignTarget?.container_code }}</div>
          <div class="text-caption" style="color: var(--muted)">Links this pre-printed QR sticker to a real bottle and records its initial receipt in the ledger.</div>
        </q-card-section>
        <q-card-section class="scroll" style="max-height: 74vh">
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="assignForm.item"
                entity="item"
                :options="items"
                option-value="id"
                option-label="name"
                label="Chemical / Item *"
                @created="(it) => items.unshift(it)"
              />
              <InlineCreateSelect
                v-model="assignForm.lab"
                entity="lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} — ${l.name}`"
                label="Lab *"
                @created="(l) => labs.push(l)"
              />
              <div class="row q-col-gutter-sm">
                <q-input v-model="assignForm.initial_quantity" type="number" step="any" min="0.0001" outlined dense label="Initial Quantity *" class="col-7" />
                <q-input v-model="assignForm.unit" outlined dense label="Unit *" class="col-5" />
              </div>
            </div>
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="assignForm.location"
                entity="location"
                :options="filteredLocations(assignForm.lab)"
                :default-lab-id="assignForm.lab"
                :labs="labs"
                :cabinet-types="cabinetTypes"
                option-value="id"
                :option-label="(l) => `${l.name} (${[l.cabinet, l.row, l.column].filter(Boolean).join('/') || l.code})`"
                label="Storage Location"
                clearable
                @created="(loc) => locations.push(loc)"
              />
              <InlineCreateSelect
                v-model="assignForm.supplier"
                entity="supplier"
                :options="suppliers"
                option-value="id"
                option-label="name"
                label="Supplier"
                clearable
                @created="(s) => suppliers.push(s)"
              />
              <div class="row q-col-gutter-sm">
                <q-input v-model="assignForm.lot_number" outlined dense label="Lot Number" class="col-6" />
                <q-input v-model="assignForm.manufacturer_sku" outlined dense label="Manufacturer SKU" class="col-6" />
              </div>
              <q-input v-model="assignForm.expiry_date" type="date" outlined dense label="Expiry Date" stack-label />
              <q-input v-model="assignForm.notes" type="textarea" rows="2" outlined dense label="Notes" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Link & Activate" @click="submitAssign" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- Edit Container Metadata Dialog -->
    <q-dialog v-model="editDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 500px">
        <q-card-section>
          <div class="text-h6 text-weight-bold">Edit {{ editTarget?.container_code }}</div>
          <div class="text-caption" style="color: var(--muted)">Container code and QR binding are preserved across edits.</div>
        </q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required *</div>
            <q-select v-model="editForm.status" :options="['active', 'quarantined', 'empty', 'disposed']" outlined dense label="Status *" />
          </div>

          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="editForm.location"
                entity="location"
                :options="filteredLocations(editTarget?.lab)"
                :default-lab-id="editTarget?.lab"
                :labs="labs"
                :cabinet-types="cabinetTypes"
                option-value="id"
                :option-label="(l) => `${l.name} (${[l.cabinet, l.row, l.column].filter(Boolean).join('/') || l.code})`"
                label="Storage Location"
                clearable
                @created="(loc) => locations.push(loc)"
              />
              <InlineCreateSelect
                v-model="editForm.supplier"
                entity="supplier"
                :options="suppliers"
                option-value="id"
                option-label="name"
                label="Supplier"
                clearable
                @created="(s) => suppliers.push(s)"
              />
              <div class="row q-col-gutter-sm">
                <q-input v-model="editForm.lot_number" outlined dense label="Lot Number" class="col-6" />
                <q-input v-model="editForm.manufacturer_sku" outlined dense label="Manufacturer SKU" class="col-6" />
              </div>
              <q-input v-model="editForm.expiry_date" type="date" outlined dense label="Expiry Date" stack-label />
              <q-input v-if="auth.isSysAdmin" v-model="editForm.custom_qr_url" outlined dense label="Custom QR URL Override (SysAdmin only)" />
              <q-input v-model="editForm.notes" type="textarea" rows="2" outlined dense label="Notes" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" label="Save Changes" @click="submitEdit" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- MATLAB Dynamic Rows × Columns A4 Print Dialog -->
    <q-dialog v-model="printDialog">
      <q-card class="dmse-card" style="min-width: 360px">
        <q-card-section>
          <div class="text-h6 text-weight-bold">Print A4 QR Sticker Sheet</div>
          <div class="text-caption" style="color: var(--muted)">
            Centered uniform square cells on A4 Portrait (210 × 297 mm). Labels print only the container code above the QR code.
          </div>
        </q-card-section>
        <q-card-section class="q-gutter-sm">
          <div class="row q-col-gutter-sm">
            <q-input v-model.number="printCols" type="number" min="1" max="10" outlined dense label="Columns" class="col-6" />
            <q-input v-model.number="printRows" type="number" min="1" max="16" outlined dense label="Rows" class="col-6" />
          </div>
          <div class="text-caption q-pa-xs rounded-borders bg-grey-2 text-dark text-center">
            Capacity: <strong>{{ printCols * printRows }}</strong> labels/page ·
            Auto-sized square cell: <strong>{{ printCellMm.toFixed(1) }} mm</strong>
          </div>
          <q-toggle v-model="printShowGrid" label="Show faint cut-guide borders" dense />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" icon="picture_as_pdf" label="Download PDF" @click="downloadLabelsPdf" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="transferDialog">
      <q-card class="dmse-card" style="min-width: 340px">
        <q-card-section class="text-h6 text-weight-bold">Move {{ activeRow?.container_code }}</q-card-section>
        <q-card-section>
          <InlineCreateSelect
            v-model="targetLocation"
            entity="location"
            :options="locations"
            :labs="labs"
            :cabinet-types="cabinetTypes"
            option-value="id"
            :option-label="(l) => `${l.lab_code} / ${l.name} (${[l.cabinet, l.row, l.column].filter(Boolean).join('/') || l.code})`"
            label="Target Location *"
            @created="(loc) => locations.push(loc)"
          />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn color="primary" label="Move" @click="submitTransfer" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <QrPreviewDialog v-model="qrPreviewOpen" :container="qrPreviewTarget" />
    <BulkDeleteDialog
      v-model="bulkDeleteOpen"
      entity="containers"
      entity-label="container(s)"
      :items="selected"
      @deleted="onBulkDeleted"
    />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import FlightsFilterConsole from '../components/FlightsFilterConsole.vue'
import InlineCreateSelect from '../components/InlineCreateSelect.vue'
import QrPreviewDialog from '../components/QrPreviewDialog.vue'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const route = useRoute()
const auth = useAuthStore()
const $q = useQuasar()

const containers = ref([])
const selected = ref([])
const expandedIds = ref(new Set())
const bulkDeleteOpen = ref(false)
const loading = ref(false)
const search = ref(String(route.query.search || ''))
const labFilter = ref(null)
const statusFilter = ref(null)
const sortBy = ref('container_code')
const descending = ref(false)
const currentPage = ref(1)
const pageSize = 25

const items = ref([])
const labs = ref([])
const locations = ref([])
const cabinetTypes = ref([])
const suppliers = ref([])

const receiveDialog = ref(false)
const recv = ref({
  container_code: '', item: null, lab: null, location: null, supplier: null,
  initial_quantity: '', unit: 'mL', lot_number: '', manufacturer_sku: '', expiry_date: '', notes: ''
})

const assignDialog = ref(false)
const assignTarget = ref(null)
const assignForm = ref({
  item: null, lab: null, location: null, supplier: null,
  initial_quantity: '', unit: 'mL', lot_number: '', manufacturer_sku: '', expiry_date: '', notes: ''
})

const editDialog = ref(false)
const editTarget = ref(null)
const editForm = ref({
  location: null, supplier: null, lot_number: '', manufacturer_sku: '',
  expiry_date: '', status: 'active', custom_qr_url: '', notes: ''
})

const printDialog = ref(false)
const printCols = ref(5)
const printRows = ref(6)
const printShowGrid = ref(false)
const printCellMm = computed(() => {
  const c = Math.max(1, Number(printCols.value) || 1)
  const r = Math.max(1, Number(printRows.value) || 1)
  const maxW = (210 - 24 - (c - 1) * 4) / c
  const maxH = (297 - 24 - (r - 1) * 4) / r
  return Math.max(5, Math.min(maxW, maxH))
})

const transferDialog = ref(false)
const activeRow = ref(null)
const targetLocation = ref(null)

const qrPreviewOpen = ref(false)
const qrPreviewTarget = ref(null)

const sortOptions = [
  { label: 'Container Code', value: 'container_code' },
  { label: 'Chemical Name', value: 'item_name' },
  { label: 'Lab', value: 'lab_code' },
  { label: 'Manufacturer SKU', value: 'manufacturer_sku' },
  { label: 'Balance', value: 'qty' },
  { label: 'Expiry', value: 'expiry_date' },
  { label: 'Status', value: 'status' }
]

watch(() => route.query.search, (val) => {
  if (val !== undefined) {
    search.value = String(val || '')
    loadContainers()
  }
})

const sortedContainers = computed(() => {
  const list = [...containers.value]
  const dir = descending.value ? -1 : 1
  const key = sortBy.value
  list.sort((a, b) => {
    if (key === 'qty') return (Number(a.current_quantity || 0) - Number(b.current_quantity || 0)) * dir
    const av = String(a[key] || '').toLowerCase()
    const bv = String(b[key] || '').toLowerCase()
    return av.localeCompare(bv, undefined, { numeric: true }) * dir
  })
  return list
})

const totalPages = computed(() => Math.max(1, Math.ceil(sortedContainers.value.length / pageSize)))
const pagedContainers = computed(() => {
  const start = (currentPage.value - 1) * pageSize
  return sortedContainers.value.slice(start, start + pageSize)
})

const allPageSelected = computed(() => {
  if (!pagedContainers.value.length) return false
  const selIds = new Set(selected.value.map((r) => r.id))
  return pagedContainers.value.every((r) => selIds.has(r.id))
})

function isSelected(row) {
  return selected.value.some((r) => r.id === row.id)
}

function toggleRowSelection(row, checked) {
  if (checked && !isSelected(row)) selected.value = [...selected.value, row]
  else if (!checked) selected.value = selected.value.filter((r) => r.id !== row.id)
}

function toggleSelectPage(checked) {
  const pageIds = new Set(pagedContainers.value.map((r) => r.id))
  if (checked) {
    const map = new Map(selected.value.map((r) => [r.id, r]))
    pagedContainers.value.forEach((r) => map.set(r.id, r))
    selected.value = Array.from(map.values())
  } else {
    selected.value = selected.value.filter((r) => !pageIds.has(r.id))
  }
}

function toggleExpand(id) {
  const next = new Set(expandedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedIds.value = next
}

function clearFilters() {
  search.value = ''
  labFilter.value = null
  statusFilter.value = null
  loadContainers()
}

function statusColor(s) {
  return { unassigned: 'secondary', active: 'positive', empty: 'grey', quarantined: 'warning', disposed: 'negative' }[s] || 'primary'
}

function formatCabinetSpot(row) {
  const parts = [row.location_cabinet, row.location_row, row.location_column].filter(Boolean)
  if (parts.length) return `Cab ${parts[0] || '—'} / Row ${parts[1] || '—'} / Col ${parts[2] || '—'}`
  return row.location_code || 'Unassigned location'
}

function filteredLocations(labId) {
  return locations.value.filter((l) => !labId || l.lab === labId)
}

async function loadContainers() {
  loading.value = true
  currentPage.value = 1
  try {
    containers.value = await fetchAllPages('/containers/', {
      search: search.value || undefined,
      lab: labFilter.value || undefined,
      status: statusFilter.value || undefined
    })
  } finally {
    loading.value = false
  }
}

function onBulkDeleted() {
  selected.value = []
  loadContainers()
}

async function loadLookups() {
  const [itemsData, labsData, locsData, cabData] = await Promise.all([
    fetchAllPages('/items/'),
    fetchAllPages('/labs/'),
    fetchAllPages('/locations/'),
    fetchAllPages('/cabinet-types/')
  ])
  items.value = itemsData
  labs.value = labsData
  locations.value = locsData
  cabinetTypes.value = cabData
  if (!auth.isGuest) {
    try {
      suppliers.value = await fetchAllPages('/suppliers/')
    } catch {
      suppliers.value = []
    }
  }
}

function openReceive() {
  recv.value = {
    container_code: '', item: null, lab: null, location: null, supplier: null,
    initial_quantity: '', unit: 'mL', lot_number: '', manufacturer_sku: '', expiry_date: '', notes: ''
  }
  receiveDialog.value = true
}

function openAssign(row) {
  assignTarget.value = row
  assignForm.value = {
    item: null, lab: row.lab || null, location: null, supplier: null,
    initial_quantity: '', unit: 'mL', lot_number: '', manufacturer_sku: row.manufacturer_sku || '',
    expiry_date: '', notes: ''
  }
  assignDialog.value = true
}

async function submitAssign() {
  try {
    const payload = { ...assignForm.value }
    if (!payload.expiry_date) delete payload.expiry_date
    const { data } = await api.post(`/containers/${assignTarget.value.id}/assign/`, payload)
    assignDialog.value = false
    $q.notify({
      type: data.storage_warning ? 'warning' : 'positive',
      message: data.storage_warning || `Linked ${data.item_name} to ${data.container_code}.`
    })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openEdit(row) {
  editTarget.value = row
  editForm.value = {
    location: row.location,
    supplier: row.supplier,
    lot_number: row.lot_number || '',
    manufacturer_sku: row.manufacturer_sku || '',
    expiry_date: row.expiry_date || '',
    status: row.status,
    custom_qr_url: row.custom_qr_url || '',
    notes: row.notes || ''
  }
  editDialog.value = true
}

async function submitEdit() {
  try {
    const payload = { ...editForm.value }
    if (!payload.expiry_date) payload.expiry_date = null
    if (!auth.isSysAdmin) delete payload.custom_qr_url
    const { data } = await api.patch(`/containers/${editTarget.value.id}/`, payload)
    editDialog.value = false
    $q.notify({ type: data.storage_warning ? 'warning' : 'positive', message: data.storage_warning || `Updated ${data.container_code}.` })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openQrPreview(row) {
  qrPreviewTarget.value = row
  qrPreviewOpen.value = true
}

async function submitReceive() {
  try {
    const payload = { ...recv.value }
    if (!payload.expiry_date) delete payload.expiry_date
    if (!(auth.isChemist || auth.isSysAdmin)) delete payload.container_code
    const { data } = await api.post('/containers/', payload)
    receiveDialog.value = false
    $q.notify({ type: data.storage_warning ? 'warning' : 'positive', message: data.storage_warning || `Received ${data.container_code}` })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

async function downloadLabelsPdf() {
  try {
    const resp = await api.post(
      '/containers/labels/pdf/',
      {
        container_ids: selected.value.map((c) => c.id),
        rows: Math.max(1, Number(printRows.value) || 6),
        cols: Math.max(1, Number(printCols.value) || 5),
        margin_x_mm: 12,
        margin_y_mm: 12,
        gap_x_mm: 4,
        gap_y_mm: 4,
        show_grid: printShowGrid.value
      },
      { responseType: 'blob' }
    )
    const url = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `dmse_qr_labels_${printCols.value}x${printRows.value}.pdf`
    a.click()
    URL.revokeObjectURL(url)
    printDialog.value = false
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openTransfer(row) {
  activeRow.value = row
  targetLocation.value = row.location
  transferDialog.value = true
}

async function submitTransfer() {
  try {
    const { data } = await api.post(`/containers/${activeRow.value.id}/transfer/`, { location: targetLocation.value })
    transferDialog.value = false
    $q.notify({ type: data.storage_warning ? 'warning' : 'positive', message: data.storage_warning || 'Container moved.' })
    loadContainers()
  } catch (err) {
    $q.notify({ type: 'negative', message: extractErrorMessage(err) })
  }
}

function openAdjust(row) {
  $q.dialog({
    title: `Adjust ${row.container_code}`,
    message: `Current: ${Number(row.current_quantity)} ${row.unit}. Enter new physical quantity:`,
    prompt: { model: String(Number(row.current_quantity)), type: 'number' },
    cancel: true
  }).onOk(async (val) => {
    try {
      await api.post(`/containers/${row.id}/adjust/`, { new_quantity: val, note: 'Manual adjustment' })
      $q.notify({ type: 'positive', message: 'Stock adjusted.' })
      loadContainers()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

function deleteContainer(row) {
  $q.dialog({
    title: `Delete ${row.container_code}?`,
    message: 'Containers with ledger/usage history cannot be deleted (dispose or merge them instead).',
    cancel: true,
    ok: { label: 'Delete', color: 'negative' }
  }).onOk(async () => {
    try {
      await api.delete(`/containers/${row.id}/`)
      $q.notify({ type: 'info', message: `Deleted ${row.container_code}.` })
      loadContainers()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(() => {
  loadContainers()
  loadLookups()
})
</script>
