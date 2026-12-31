<template>
  <q-page class="dmse-flights-shell">
    <FlightsFilterConsole
      title="Labs, Cabinets & Storage Hierarchy"
      subtitle="Manage department laboratories, cabinet/row/column locations, cabinet types, compatibility rules, and suppliers."
      v-model:search="search"
      placeholder="Search labs, location codes, cabinet / row / column, cabinet types, or suppliers…"
      :has-active-filters="Boolean(search)"
      @clear-filters="search = ''"
    >
      <template v-slot:actions>
        <q-btn v-if="auth.isSysAdmin && tab === 'labs'" class="dmse-gradient-btn" icon="add" label="Add Lab" @click="openLabDialog()" />
        <q-btn v-if="auth.canAdjustOrImport && tab === 'locations'" class="dmse-gradient-btn" icon="add_location" label="Add Location" @click="openLocDialog()" />
        <q-btn v-if="auth.canManageCatalogue && tab === 'cabinets'" class="dmse-gradient-btn" icon="add" label="Add Cabinet Type" @click="openCabDialog()" />
        <template v-if="tab === 'rules'">
          <q-btn v-if="auth.canManageCatalogue" color="primary" icon="add" label="Storage Group" @click="openGroupDialog()" />
          <q-btn v-if="auth.canManageCatalogue" color="secondary" icon="rule" label="Rule" @click="openRuleDialog()" />
          <q-btn v-if="auth.canAdjustOrImport" outline color="primary" icon="local_shipping" label="Supplier" @click="openSupplierDialog()" />
        </template>
      </template>
    </FlightsFilterConsole>

    <q-tabs v-model="tab" dense align="left" active-color="accent" indicator-color="accent" class="q-mb-md" no-caps>
      <q-tab name="labs" icon="meeting_room" :label="`Labs (${labs.length})`" />
      <q-tab name="locations" icon="inventory_2" :label="`Locations & Units (${locations.length})`" />
      <q-tab name="cabinets" icon="category" :label="`Cabinet Types (${cabinetTypes.length})`" />
      <q-tab name="rules" icon="health_and_safety" label="Groups, Rules & Suppliers" />
    </q-tabs>

    <q-tab-panels v-model="tab" animated class="bg-transparent">
      <!-- TAB 1: LABS -->
      <q-tab-panel name="labs" class="q-pa-none">
        <div class="row items-center justify-between q-mb-sm">
          <q-btn
            v-if="auth.isSysAdmin && selectedLabs.length"
            dense color="negative" icon="delete_sweep"
            :label="`Delete Selected (${selectedLabs.length})`"
            @click="openBulkDelete('labs', 'lab(s)', selectedLabs)"
          />
          <q-space />
          <VisualizerSortBar :options="labSortOpts" v-model:sort-by="labPag.sortBy" v-model:descending="labPag.descending" />
        </div>
        <q-table :rows="filteredLabs" :columns="labColumns" row-key="id" :selection="auth.isSysAdmin ? 'multiple' : 'none'" v-model:selected="selectedLabs" v-model:pagination="labPag" flat class="dmse-table" :grid="$q.screen.lt.md">
          <template v-slot:body-cell-is_active="props">
            <q-td :props="props">
              <q-badge :color="props.row.is_active ? 'positive' : 'grey'">{{ props.row.is_active ? 'Active' : 'Inactive' }}</q-badge>
            </q-td>
          </template>
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs" v-if="auth.isSysAdmin">
              <q-btn flat round dense size="sm" color="primary" icon="edit" title="Edit Lab" @click="openLabDialog(props.row)" />
              <q-btn flat round dense size="sm" color="negative" icon="delete_outline" title="Delete Lab" @click="deleteEntity('/labs/', props.row.id, `lab ${props.row.code}`)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <!-- TAB 2: LOCATIONS -->
      <q-tab-panel name="locations" class="q-pa-none">
        <div class="row items-center justify-between q-mb-sm">
          <q-btn
            v-if="auth.canAdjustOrImport && selectedLocs.length"
            dense color="negative" icon="delete_sweep"
            :label="`Delete Selected (${selectedLocs.length})`"
            @click="openBulkDelete('locations', 'location(s)', selectedLocs)"
          />
          <q-space />
          <VisualizerSortBar :options="locSortOpts" v-model:sort-by="locPag.sortBy" v-model:descending="locPag.descending" />
        </div>
        <q-table :rows="filteredLocations" :columns="locationColumns" row-key="id" :selection="auth.canAdjustOrImport ? 'multiple' : 'none'" v-model:selected="selectedLocs" v-model:pagination="locPag" flat class="dmse-table" :grid="$q.screen.lt.md">
          <template v-slot:body-cell-is_active="props">
            <q-td :props="props">
              <q-badge :color="props.row.is_active ? 'positive' : 'grey'">{{ props.row.is_active ? 'Active' : 'Inactive' }}</q-badge>
            </q-td>
          </template>
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs" v-if="auth.canAdjustOrImport">
              <q-btn flat round dense size="sm" color="primary" icon="edit" title="Edit Location" @click="openLocDialog(props.row)" />
              <q-btn flat round dense size="sm" color="negative" icon="delete_outline" title="Delete Location" @click="deleteEntity('/locations/', props.row.id, `location ${props.row.code}`)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <!-- TAB 3: CABINET TYPES -->
      <q-tab-panel name="cabinets" class="q-pa-none">
        <div class="row items-center justify-between q-mb-sm">
          <q-btn
            v-if="auth.canManageCatalogue && selectedCabs.length"
            dense color="negative" icon="delete_sweep"
            :label="`Delete Selected (${selectedCabs.length})`"
            @click="openBulkDelete('cabinet_types', 'cabinet type(s)', selectedCabs)"
          />
          <q-space />
          <VisualizerSortBar :options="cabSortOpts" v-model:sort-by="cabPag.sortBy" v-model:descending="cabPag.descending" />
        </div>
        <q-table :rows="filteredCabinets" :columns="cabinetColumns" row-key="id" :selection="auth.canManageCatalogue ? 'multiple' : 'none'" v-model:selected="selectedCabs" v-model:pagination="cabPag" flat class="dmse-table" :grid="$q.screen.lt.md">
          <template v-slot:body-cell-is_active="props">
            <q-td :props="props">
              <q-badge :color="props.row.is_active ? 'positive' : 'grey'">{{ props.row.is_active ? 'Active' : 'Inactive' }}</q-badge>
            </q-td>
          </template>
          <template v-slot:body-cell-actions="props">
            <q-td :props="props" class="q-gutter-xs" v-if="auth.canManageCatalogue">
              <q-btn flat round dense size="sm" color="primary" icon="edit" title="Edit Cabinet Type" @click="openCabDialog(props.row)" />
              <q-btn flat round dense size="sm" color="negative" icon="delete_outline" title="Delete Cabinet Type" @click="deleteEntity('/cabinet-types/', props.row.id, `cabinet type ${props.row.name}`)" />
            </q-td>
          </template>
        </q-table>
      </q-tab-panel>

      <!-- TAB 4: STORAGE GROUPS, RULES & SUPPLIERS -->
      <q-tab-panel name="rules" class="q-pa-none q-gutter-md">
        <q-card class="dmse-card" flat>
          <q-card-section class="row items-center justify-between q-gutter-sm">
            <div class="row items-center q-gutter-sm">
              <div class="text-subtitle1 text-weight-bold">Storage Groups ({{ storageGroups.length }})</div>
              <q-btn
                v-if="auth.canManageCatalogue && selectedGroups.length"
                dense size="sm" color="negative" icon="delete_sweep"
                :label="`Delete (${selectedGroups.length})`"
                @click="openBulkDelete('storage_groups', 'storage group(s)', selectedGroups)"
              />
            </div>
            <VisualizerSortBar :options="groupSortOpts" v-model:sort-by="groupPag.sortBy" v-model:descending="groupPag.descending" />
          </q-card-section>
          <q-table :rows="storageGroups" :columns="groupColumns" row-key="id" :selection="auth.canManageCatalogue ? 'multiple' : 'none'" v-model:selected="selectedGroups" v-model:pagination="groupPag" flat dense>
            <template v-slot:body-cell-actions="props">
              <q-td :props="props" class="q-gutter-xs" v-if="auth.canManageCatalogue">
                <q-btn flat round dense size="sm" color="primary" icon="edit" @click="openGroupDialog(props.row)" />
                <q-btn flat round dense size="sm" color="negative" icon="delete_outline" @click="deleteEntity('/storage-groups/', props.row.id, `storage group ${props.row.code}`)" />
              </q-td>
            </template>
          </q-table>
        </q-card>

        <q-card class="dmse-card" flat>
          <q-card-section class="row items-center justify-between q-gutter-sm">
            <div class="row items-center q-gutter-sm">
              <div class="text-subtitle1 text-weight-bold">Compatibility Rules ({{ rules.length }})</div>
              <q-btn
                v-if="auth.canManageCatalogue && selectedRules.length"
                dense size="sm" color="negative" icon="delete_sweep"
                :label="`Delete (${selectedRules.length})`"
                @click="openBulkDelete('storage_rules', 'rule(s)', selectedRules)"
              />
            </div>
            <VisualizerSortBar :options="ruleSortOpts" v-model:sort-by="rulePag.sortBy" v-model:descending="rulePag.descending" />
          </q-card-section>
          <q-table :rows="rules" :columns="ruleColumns" row-key="id" :selection="auth.canManageCatalogue ? 'multiple' : 'none'" v-model:selected="selectedRules" v-model:pagination="rulePag" flat dense>
            <template v-slot:body-cell-rule_mode="props">
              <q-td :props="props">
                <q-badge :color="props.row.rule_mode === 'block' ? 'negative' : (props.row.rule_mode === 'warn' ? 'warning' : 'positive')" :text-color="props.row.rule_mode === 'warn' ? 'black' : 'white'">
                  {{ props.row.rule_mode }}
                </q-badge>
              </q-td>
            </template>
            <template v-slot:body-cell-actions="props">
              <q-td :props="props" class="q-gutter-xs" v-if="auth.canManageCatalogue">
                <q-btn flat round dense size="sm" color="primary" icon="edit" @click="openRuleDialog(props.row)" />
                <q-btn flat round dense size="sm" color="negative" icon="delete_outline" @click="deleteEntity('/storage-rules/', props.row.id, 'compatibility rule')" />
              </q-td>
            </template>
          </q-table>
        </q-card>

        <q-card class="dmse-card" flat>
          <q-card-section class="row items-center justify-between q-gutter-sm">
            <div class="row items-center q-gutter-sm">
              <div class="text-subtitle1 text-weight-bold">Suppliers ({{ suppliers.length }})</div>
              <q-btn
                v-if="auth.canAdjustOrImport && selectedSuppliers.length"
                dense size="sm" color="negative" icon="delete_sweep"
                :label="`Delete (${selectedSuppliers.length})`"
                @click="openBulkDelete('suppliers', 'supplier(s)', selectedSuppliers)"
              />
            </div>
            <VisualizerSortBar :options="supSortOpts" v-model:sort-by="supPag.sortBy" v-model:descending="supPag.descending" />
          </q-card-section>
          <q-table :rows="suppliers" :columns="supplierColumns" row-key="id" :selection="auth.canAdjustOrImport ? 'multiple' : 'none'" v-model:selected="selectedSuppliers" v-model:pagination="supPag" flat dense>
            <template v-slot:body-cell-actions="props">
              <q-td :props="props" class="q-gutter-xs" v-if="auth.canAdjustOrImport">
                <q-btn flat round dense size="sm" color="primary" icon="edit" @click="openSupplierDialog(props.row)" />
                <q-btn flat round dense size="sm" color="negative" icon="delete_outline" @click="deleteEntity('/suppliers/', props.row.id, `supplier ${props.row.name}`)" />
              </q-td>
            </template>
          </q-table>
        </q-card>
      </q-tab-panel>
    </q-tab-panels>

    <!-- LAB DIALOG -->
    <q-dialog v-model="labDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 460px">
        <q-card-section class="text-h6 text-weight-bold">{{ labForm.id ? 'Edit Lab' : 'Create Lab' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="row q-col-gutter-sm">
              <q-input v-model="labForm.code" outlined dense label="Lab Code *" class="col-5" />
              <q-input v-model="labForm.name" outlined dense label="Lab Name *" class="col-7" />
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <div class="row q-col-gutter-sm">
                <q-input v-model="labForm.building" outlined dense label="Building" class="col-4" />
                <q-input v-model="labForm.floor" outlined dense label="Floor" class="col-4" />
                <q-input v-model="labForm.room" outlined dense label="Room" class="col-4" />
              </div>
              <q-input v-model="labForm.incharge_name" outlined dense label="In-Charge Name" />
              <div class="row q-col-gutter-sm">
                <q-input v-model="labForm.incharge_email" type="email" outlined dense label="In-Charge Email" class="col-7" />
                <q-input v-model="labForm.incharge_phone" outlined dense label="Phone" class="col-5" />
              </div>
              <q-input v-model="labForm.description" type="textarea" rows="2" outlined dense label="Description" />
              <q-toggle v-model="labForm.is_active" label="Active" color="positive" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="labForm.id ? 'Save' : 'Create'" @click="saveLab" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- LOCATION DIALOG (with InlineCreateSelect for Lab & Cabinet Type) -->
    <q-dialog v-model="locDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 480px">
        <q-card-section class="text-h6 text-weight-bold">{{ locForm.id ? 'Edit Location / Unit' : 'Create Storage Location / Unit' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="locForm.lab"
                entity="lab"
                :options="labs"
                option-value="id"
                :option-label="(l) => `${l.code} - ${l.name}`"
                label="Lab *"
                @created="(l) => labs.push(l)"
              />
              <InlineCreateSelect
                v-model="locForm.cabinet_type"
                entity="cabinet_type"
                :options="cabinetTypes"
                option-value="id"
                option-label="name"
                label="Cabinet Type *"
                @created="(c) => cabinetTypes.push(c)"
              />
              <q-input v-model="locForm.name" outlined dense label="Location Name *" />
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Location Code</div>
            <q-input
              v-if="auth.isSysAdmin"
              v-model="locForm.code"
              outlined dense
              label="Location Code (SysAdmin override — auto-generated if blank)"
            />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ locForm.id ? `Current Code: ${locForm.code} (override restricted to SysAdmin)` : 'Location code auto-assigned by system' }}
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Cabinet / Row / Column</div>
            <div class="q-gutter-y-sm">
              <div class="row q-col-gutter-sm">
                <q-input v-model="locForm.cabinet" outlined dense label="Cabinet" class="col-4" />
                <q-input v-model="locForm.row" outlined dense label="Row" class="col-4" />
                <q-input v-model="locForm.column" outlined dense label="Column" class="col-4" />
              </div>
              <q-input v-model="locForm.notes" outlined dense label="Notes" />
              <q-toggle v-model="locForm.is_active" label="Active" color="positive" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="locForm.id ? 'Save' : 'Create'" @click="saveLocation" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- CABINET TYPE DIALOG -->
    <q-dialog v-model="cabDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 400px">
        <q-card-section class="text-h6 text-weight-bold">{{ cabForm.id ? 'Edit Cabinet Type' : 'Add Cabinet Type' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <q-input v-model="cabForm.name" outlined dense label="Name *" />
          </div>
          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Code</div>
            <q-input v-if="auth.isSysAdmin" v-model="cabForm.code" outlined dense label="Code (SysAdmin override — auto-generated if blank)" />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ cabForm.id ? `Current Code: ${cabForm.code} (override restricted to SysAdmin)` : 'Code auto-assigned by system' }}
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <q-input v-model="cabForm.description" type="textarea" rows="2" outlined dense label="Description" />
              <q-toggle v-model="cabForm.is_active" label="Active" color="positive" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="cabForm.id ? 'Save' : 'Create'" @click="saveCabinetType" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- STORAGE GROUP DIALOG -->
    <q-dialog v-model="groupDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 400px">
        <q-card-section class="text-h6 text-weight-bold">{{ groupForm.id ? 'Edit Storage Group' : 'Add Storage Group' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <q-input v-model="groupForm.name" outlined dense label="Name *" />
          </div>
          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Code</div>
            <q-input v-if="auth.isSysAdmin" v-model="groupForm.code" outlined dense label="Code (SysAdmin override — auto-generated if blank)" />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ groupForm.id ? `Current Code: ${groupForm.code} (override restricted to SysAdmin)` : 'Code auto-assigned by system' }}
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <q-input v-model="groupForm.description" type="textarea" rows="2" outlined dense label="Description" />
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="groupForm.id ? 'Save' : 'Create'" @click="saveGroup" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- COMPATIBILITY RULE DIALOG -->
    <q-dialog v-model="ruleDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 420px">
        <q-card-section class="text-h6 text-weight-bold">{{ ruleForm.id ? 'Edit Compatibility Rule' : 'Add Compatibility Rule' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <div class="q-gutter-y-sm">
              <InlineCreateSelect
                v-model="ruleForm.storage_group"
                entity="storage_group"
                :options="storageGroups"
                option-value="id"
                option-label="name"
                label="Storage Group *"
                @created="(g) => storageGroups.push(g)"
              />
              <InlineCreateSelect
                v-model="ruleForm.cabinet_type"
                entity="cabinet_type"
                :options="cabinetTypes"
                option-value="id"
                option-label="name"
                label="Cabinet Type *"
                @created="(c) => cabinetTypes.push(c)"
              />
              <q-select v-model="ruleForm.rule_mode" :options="['allowed', 'warn', 'block']" outlined dense label="Rule Mode *" />
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <q-input v-model="ruleForm.note" outlined dense label="Note" />
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="ruleForm.id ? 'Save' : 'Create'" @click="saveRule" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- SUPPLIER DIALOG -->
    <q-dialog v-model="supplierDialog">
      <q-card class="dmse-card" style="width: 100%; max-width: 440px">
        <q-card-section class="text-h6 text-weight-bold">{{ supplierForm.id ? 'Edit Supplier' : 'Add Supplier' }}</q-card-section>
        <q-card-section>
          <div class="dmse-schema-section dmse-schema-section-required">
            <div class="dmse-schema-title dmse-schema-title-required">Required Parameters *</div>
            <q-input v-model="supplierForm.name" outlined dense label="Supplier Name *" />
          </div>
          <div class="dmse-schema-section dmse-schema-section-auto">
            <div class="dmse-schema-title dmse-schema-title-auto">Supplier Code</div>
            <q-input v-if="auth.isSysAdmin" v-model="supplierForm.code" outlined dense label="Code (SysAdmin override — auto-generated if blank)" />
            <div v-else class="dmse-auto-badge">
              <q-icon name="auto_awesome" size="16px" color="primary" />
              {{ supplierForm.id ? `Current Code: ${supplierForm.code} (override restricted to SysAdmin)` : 'Supplier code auto-assigned by system' }}
            </div>
          </div>
          <div class="dmse-schema-section dmse-schema-section-optional">
            <div class="dmse-schema-title dmse-schema-title-optional">Optional Details</div>
            <div class="q-gutter-y-sm">
              <q-input v-model="supplierForm.contact_name" outlined dense label="Contact Name" />
              <div class="row q-col-gutter-sm">
                <q-input v-model="supplierForm.email" type="email" outlined dense label="Email" class="col-7" />
                <q-input v-model="supplierForm.phone" outlined dense label="Phone" class="col-5" />
              </div>
              <q-input v-model="supplierForm.catalog_url" outlined dense label="Catalog URL" />
              <q-toggle v-model="supplierForm.is_active" label="Active" color="positive" />
            </div>
          </div>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Cancel" v-close-popup />
          <q-btn class="dmse-gradient-btn" :label="supplierForm.id ? 'Save' : 'Create'" @click="saveSupplier" />
        </q-card-actions>
      </q-card>
    </q-dialog>
    <BulkDeleteDialog
      v-model="bulkDialog"
      :entity="bulkEntity"
      :entity-label="bulkLabel"
      :items="bulkItems"
      @deleted="onBulkDeleted"
    />
  </q-page>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useQuasar } from 'quasar'
import api, { extractErrorMessage, fetchAllPages } from '../services/api'
import { useAuthStore } from '../stores/auth'
import FlightsFilterConsole from '../components/FlightsFilterConsole.vue'
import InlineCreateSelect from '../components/InlineCreateSelect.vue'
import BulkDeleteDialog from '../components/BulkDeleteDialog.vue'
import VisualizerSortBar from '../components/VisualizerSortBar.vue'

const auth = useAuthStore()
const $q = useQuasar()

const tab = ref('labs')
const search = ref('')
const labs = ref([])
const locations = ref([])
const cabinetTypes = ref([])
const storageGroups = ref([])
const rules = ref([])
const suppliers = ref([])

const selectedLabs = ref([])
const selectedLocs = ref([])
const selectedCabs = ref([])
const selectedGroups = ref([])
const selectedRules = ref([])
const selectedSuppliers = ref([])

const bulkDialog = ref(false)
const bulkEntity = ref('labs')
const bulkLabel = ref('record(s)')
const bulkItems = ref([])

function openBulkDelete(entity, label, items) {
  bulkEntity.value = entity
  bulkLabel.value = label
  bulkItems.value = items
  bulkDialog.value = true
}

function onBulkDeleted() {
  selectedLabs.value = []
  selectedLocs.value = []
  selectedCabs.value = []
  selectedGroups.value = []
  selectedRules.value = []
  selectedSuppliers.value = []
  loadAll()
}

const labPag = ref({ sortBy: 'code', descending: false, rowsPerPage: 20 })
const locPag = ref({ sortBy: 'lab_code', descending: false, rowsPerPage: 20 })
const cabPag = ref({ sortBy: 'name', descending: false, rowsPerPage: 20 })
const groupPag = ref({ sortBy: 'code', descending: false, rowsPerPage: 15 })
const rulePag = ref({ sortBy: 'storage_group_name', descending: false, rowsPerPage: 15 })
const supPag = ref({ sortBy: 'name', descending: false, rowsPerPage: 15 })

const labSortOpts = [{ label: 'Code', value: 'code' }, { label: 'Name', value: 'name' }, { label: 'Spots', value: 'location_count' }]
const locSortOpts = [{ label: 'Lab', value: 'lab_code' }, { label: 'Code', value: 'code' }, { label: 'Name', value: 'name' }, { label: 'Cabinet Type', value: 'cabinet_type_name' }]
const cabSortOpts = [{ label: 'Name', value: 'name' }, { label: 'Code', value: 'code' }]
const groupSortOpts = [{ label: 'Code', value: 'code' }, { label: 'Name', value: 'name' }]
const ruleSortOpts = [{ label: 'Group', value: 'storage_group_name' }, { label: 'Cabinet', value: 'cabinet_type_name' }, { label: 'Mode', value: 'rule_mode' }]
const supSortOpts = [{ label: 'Name', value: 'name' }, { label: 'Code', value: 'code' }]

const labColumns = [
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Lab Name', field: 'name', align: 'left', sortable: true },
  { name: 'room', label: 'Location', field: (r) => [r.building, r.floor, r.room].filter(Boolean).join(' · ') || '—', align: 'left', sortable: true },
  { name: 'incharge_name', label: 'In-Charge', field: (r) => r.incharge_name || '—', align: 'left', sortable: true },
  { name: 'location_count', label: 'Spots', field: 'location_count', align: 'right', sortable: true },
  { name: 'is_active', label: 'Status', field: 'is_active', align: 'center', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]
const locationColumns = [
  { name: 'lab_code', label: 'Lab', field: 'lab_code', align: 'left', sortable: true },
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Storage Location / Unit', field: 'name', align: 'left', sortable: true },
  { name: 'cabinet_type_name', label: 'Cabinet Type', field: 'cabinet_type_name', align: 'left', sortable: true },
  { name: 'spot', label: 'Cabinet / Row / Column', field: (r) => [r.cabinet, r.row, r.column].filter(Boolean).join(' / ') || '—', align: 'left', sortable: true },
  { name: 'is_active', label: 'Status', field: 'is_active', align: 'center', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]
const cabinetColumns = [
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Cabinet Type', field: 'name', align: 'left', sortable: true },
  { name: 'description', label: 'Description', field: (r) => r.description || '—', align: 'left', sortable: true },
  { name: 'is_active', label: 'Status', field: 'is_active', align: 'center', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]
const groupColumns = [
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Name', field: 'name', align: 'left', sortable: true },
  { name: 'description', label: 'Description', field: (r) => r.description || '—', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]
const ruleColumns = [
  { name: 'storage_group_name', label: 'Storage Group', field: 'storage_group_name', align: 'left', sortable: true },
  { name: 'cabinet_type_name', label: 'Cabinet Type', field: 'cabinet_type_name', align: 'left', sortable: true },
  { name: 'rule_mode', label: 'Mode', field: 'rule_mode', align: 'center', sortable: true },
  { name: 'note', label: 'Note', field: (r) => r.note || '—', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]
const supplierColumns = [
  { name: 'code', label: 'Code', field: 'code', align: 'left', sortable: true },
  { name: 'name', label: 'Name', field: 'name', align: 'left', sortable: true },
  { name: 'email', label: 'Email', field: (r) => r.email || '—', align: 'left', sortable: true },
  { name: 'phone', label: 'Phone', field: (r) => r.phone || '—', align: 'left', sortable: true },
  { name: 'actions', label: 'Actions', align: 'center' }
]

const filteredLabs = computed(() => {
  const q = (search.value || '').toLowerCase()
  return q ? labs.value.filter((l) => [l.code, l.name, l.building, l.room].some((v) => String(v || '').toLowerCase().includes(q))) : labs.value
})
const filteredLocations = computed(() => {
  const q = (search.value || '').toLowerCase()
  return q ? locations.value.filter((l) => [l.lab_code, l.code, l.name, l.cabinet_type_name, l.cabinet, l.row, l.column].some((v) => String(v || '').toLowerCase().includes(q))) : locations.value
})
const filteredCabinets = computed(() => {
  const q = (search.value || '').toLowerCase()
  return q ? cabinetTypes.value.filter((c) => [c.code, c.name, c.description].some((v) => String(v || '').toLowerCase().includes(q))) : cabinetTypes.value
})

const labDialog = ref(false)
const labForm = ref({ id: null, code: '', name: '', building: '', floor: '', room: '', incharge_name: '', incharge_email: '', incharge_phone: '', description: '', is_active: true })
const locDialog = ref(false)
const locForm = ref({ id: null, lab: null, cabinet_type: null, code: '', name: '', cabinet: '', row: '', column: '', notes: '', is_active: true })
const cabDialog = ref(false)
const cabForm = ref({ id: null, code: '', name: '', description: '', is_active: true })
const groupDialog = ref(false)
const groupForm = ref({ id: null, code: '', name: '', description: '' })
const ruleDialog = ref(false)
const ruleForm = ref({ id: null, storage_group: null, cabinet_type: null, rule_mode: 'warn', note: '' })
const supplierDialog = ref(false)
const supplierForm = ref({ id: null, code: '', name: '', contact_name: '', email: '', phone: '', catalog_url: '', is_active: true })

async function loadAll() {
  const [lData, locData, cData, gData, rData, sData] = await Promise.all([
    fetchAllPages('/labs/'),
    fetchAllPages('/locations/'),
    fetchAllPages('/cabinet-types/'),
    fetchAllPages('/storage-groups/'),
    fetchAllPages('/storage-rules/'),
    fetchAllPages('/suppliers/')
  ])
  labs.value = lData
  locations.value = locData
  cabinetTypes.value = cData
  storageGroups.value = gData
  rules.value = rData
  suppliers.value = sData
}

function openLabDialog(row = null) {
  labForm.value = row ? { ...row } : { id: null, code: '', name: '', building: '', floor: '', room: '', incharge_name: '', incharge_email: '', incharge_phone: '', description: '', is_active: true }
  labDialog.value = true
}
function openLocDialog(row = null) {
  locForm.value = row ? { ...row } : { id: null, lab: labs.value[0]?.id || null, cabinet_type: cabinetTypes.value[0]?.id || null, code: '', name: '', cabinet: '', row: '', column: '', notes: '', is_active: true }
  locDialog.value = true
}
function openCabDialog(row = null) {
  cabForm.value = row ? { ...row } : { id: null, code: '', name: '', description: '', is_active: true }
  cabDialog.value = true
}
function openGroupDialog(row = null) {
  groupForm.value = row ? { ...row } : { id: null, code: '', name: '', description: '' }
  groupDialog.value = true
}
function openRuleDialog(row = null) {
  ruleForm.value = row ? { ...row } : { id: null, storage_group: storageGroups.value[0]?.id || null, cabinet_type: cabinetTypes.value[0]?.id || null, rule_mode: 'warn', note: '' }
  ruleDialog.value = true
}
function openSupplierDialog(row = null) {
  supplierForm.value = row ? { ...row } : { id: null, code: '', name: '', contact_name: '', email: '', phone: '', catalog_url: '', is_active: true }
  supplierDialog.value = true
}

async function saveLab() {
  try {
    if (labForm.value.id) await api.patch(`/labs/${labForm.value.id}/`, labForm.value)
    else await api.post('/labs/', labForm.value)
    labDialog.value = false
    $q.notify({ type: 'positive', message: 'Lab saved.' })
    loadAll()
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}
async function saveLocation() {
  try {
    const payload = { ...locForm.value }
    if (!auth.isSysAdmin) delete payload.code
    if (locForm.value.id) await api.patch(`/locations/${locForm.value.id}/`, payload)
    else await api.post('/locations/', payload)
    locDialog.value = false
    $q.notify({ type: 'positive', message: 'Location saved.' })
    loadAll()
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}
async function saveCabinetType() {
  try {
    const payload = { ...cabForm.value }
    if (!auth.isSysAdmin) delete payload.code
    let saved
    if (cabForm.value.id) {
      const { data } = await api.patch(`/cabinet-types/${cabForm.value.id}/`, payload)
      saved = data
    } else {
      const { data } = await api.post('/cabinet-types/', payload)
      saved = data
    }
    cabDialog.value = false
    await loadAll()
    if (locDialog.value && saved?.id) locForm.value.cabinet_type = saved.id
    $q.notify({ type: 'positive', message: 'Cabinet type saved.' })
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}
async function saveGroup() {
  try {
    const payload = { ...groupForm.value }
    if (!auth.isSysAdmin) delete payload.code
    if (groupForm.value.id) await api.patch(`/storage-groups/${groupForm.value.id}/`, payload)
    else await api.post('/storage-groups/', payload)
    groupDialog.value = false
    $q.notify({ type: 'positive', message: 'Storage group saved.' })
    loadAll()
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}
async function saveRule() {
  try {
    if (ruleForm.value.id) await api.patch(`/storage-rules/${ruleForm.value.id}/`, ruleForm.value)
    else await api.post('/storage-rules/', ruleForm.value)
    ruleDialog.value = false
    $q.notify({ type: 'positive', message: 'Compatibility rule saved.' })
    loadAll()
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}
async function saveSupplier() {
  try {
    const payload = { ...supplierForm.value }
    if (!auth.isSysAdmin) delete payload.code
    if (supplierForm.value.id) await api.patch(`/suppliers/${supplierForm.value.id}/`, payload)
    else await api.post('/suppliers/', payload)
    supplierDialog.value = false
    $q.notify({ type: 'positive', message: 'Supplier saved.' })
    loadAll()
  } catch (err) { $q.notify({ type: 'negative', message: extractErrorMessage(err) }) }
}

function deleteEntity(basePath, id, label) {
  $q.dialog({
    title: `Delete ${label}?`,
    message: 'This cannot be undone. Dependent records will block deletion.',
    cancel: true,
    ok: { label: 'Delete', color: 'negative' }
  }).onOk(async () => {
    try {
      await api.delete(`${basePath}${id}/`)
      $q.notify({ type: 'info', message: `Deleted ${label}.` })
      loadAll()
    } catch (err) {
      $q.notify({ type: 'negative', message: extractErrorMessage(err) })
    }
  })
}

onMounted(loadAll)
</script>
