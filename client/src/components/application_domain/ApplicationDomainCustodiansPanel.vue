<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import PersonSelect from '../shared/PersonSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import UserLink from '../shared/UserLink.vue';
import { ApiError } from '../../services/auth';
import {
  addApplicationDomainCustodian,
  removeApplicationDomainCustodian,
  searchApplicationDomainCustodianCandidates,
  type ApplicationDomainCustodians,
  type ApplicationDomainCustodianAssignment,
  type ApplicationDomainPerson,
} from '../../services/applicationDomains';

const props = defineProps<{
  domainId: number;
  domainName: string;
  data: ApplicationDomainCustodians | null;
  loading: boolean;
  loadError: boolean;
}>();
const emit = defineEmits<{ 'update:data': [data: ApplicationDomainCustodians]; retry: [] }>();
// Search and pagination only change this contact view, never the saved responsibilities.
const search = ref('');
const roleFilter = ref<string | null>(null);
const page = ref(1);
const pageSize = 5;
const addDialog = ref<HTMLDialogElement | null>(null);
const removeDialog = ref<HTMLDialogElement | null>(null);
const selectedPerson = ref<ApplicationDomainPerson | null>(null);
const removeTarget = ref<ApplicationDomainCustodianAssignment | null>(null);
// Both technical responsibilities share an assignment workflow with an explicit role.
const assignmentRole =
  ref<NonNullable<ApplicationDomainCustodianAssignment['role']>>('data_custodian');
function roleLabel(role: string) {
  // Human-readable responsibility names stay distinct from platform roles.
  return role === 'data_engineer'
    ? 'Data Engineer'
    : role === 'application_domain_owner'
      ? 'Application Domain Owner'
      : 'Data Custodian';
}
const selectedRoleLabel = computed(() => roleLabel(assignmentRole.value));
const adding = ref(false);
const removing = ref(false);
const addError = ref('');
const removeError = ref('');
const success = ref('');
const canManage = computed(() => props.data?.permissions.can_manage_custodians === true);
const roleOptions: AppSelectOption<string | null>[] = [
  { value: null, label: 'All roles' },
  { value: 'application_domain_owner', label: 'Application Domain Owner' },
  { value: 'data_custodian', label: 'Data Custodian' },
  { value: 'data_engineer', label: 'Data Engineer' },
];
const people = computed(() =>
  props.data
    ? [
        {
          key: 'owner',
          user: props.data.application_domain_owner,
          role: 'application_domain_owner',
          added: null,
          assignment: null,
        },
        ...props.data.assignments.map((assignment) => ({
          key: `custodian-${assignment.id}`,
          user: assignment.user,
          role: assignment.role ?? 'data_custodian',
          added: assignment.created_at,
          assignment,
        })),
      ]
    : [],
);
const filtered = computed(() => {
  // Role and text filters combine so owners and custodians remain clearly distinguished.
  const query = search.value.trim().toLocaleLowerCase();
  return people.value.filter(
    (person) =>
      (!roleFilter.value || person.role === roleFilter.value) &&
      (!query ||
        `${person.user.display_name} ${person.user.email}`.toLocaleLowerCase().includes(query)),
  );
});
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)));
const visible = computed(() =>
  filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize),
);

function changeSearch(value: string) {
  // Start at the first matching contact whenever the reader changes their search.
  search.value = value;
  page.value = 1;
}
function changeRole(value: string | null) {
  // Changing the role filter must not leave an empty later page selected.
  roleFilter.value = value;
  page.value = 1;
}
function formatDate(value: string | null) {
  // Assignments are recorded in UTC and displayed in the reader's local date format.
  return value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
        new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`),
      )
    : '—';
}
function selectPerson(person: ApplicationDomainPerson | null) {
  // A changed selection resolves the previous required-person error without discarding the chosen user.
  selectedPerson.value = person;
  addError.value = '';
}
async function openAdd(role: 'data_custodian' | 'data_engineer' = 'data_custodian') {
  // Only a checked manager can start assigning technical custody.
  if (!canManage.value || adding.value) return;
  assignmentRole.value = role;
  selectedPerson.value = null;
  addError.value = '';
  success.value = '';
  addDialog.value?.showModal();
  await nextTick();
  addDialog.value?.querySelector<HTMLInputElement>('[role="combobox"]')?.focus();
}
function closeAdd() {
  // Keep the pending assignment visible until the server has accepted or rejected it.
  if (!adding.value) addDialog.value?.close();
}
async function addCustodian() {
  // Failures preserve the selected person so the owner can retry the same request.
  if (!canManage.value || !props.data || adding.value) return;
  if (!selectedPerson.value) {
    addError.value = `Choose a user before assigning a ${selectedRoleLabel.value.toLowerCase()}.`;
    return;
  }
  adding.value = true;
  addError.value = '';
  try {
    const assignment = await addApplicationDomainCustodian(
      props.domainId,
      selectedPerson.value.id,
      assignmentRole.value,
    );
    emit('update:data', { ...props.data, assignments: [...props.data.assignments, assignment] });
    addDialog.value?.close();
    success.value = `${assignment.user.display_name} was assigned as ${selectedRoleLabel.value}.`;
    page.value = 1;
  } catch (caught) {
    addError.value =
      caught instanceof ApiError && caught.status === 409
        ? `This user is already a ${selectedRoleLabel.value.toLowerCase()} for this application domain. Refresh the contacts and try again.`
        : `The ${selectedRoleLabel.value.toLowerCase()} could not be assigned. Try again.`;
  } finally {
    adding.value = false;
  }
}
async function openRemove(assignment: ApplicationDomainCustodianAssignment) {
  // Name the exact responsibility before requesting its removal.
  if (!canManage.value || removing.value) return;
  removeTarget.value = assignment;
  removeError.value = '';
  success.value = '';
  await nextTick();
  removeDialog.value?.showModal();
}
function closeRemove() {
  // Cancel never changes a saved responsibility and cannot dismiss an in-flight removal.
  if (removing.value) return;
  removeDialog.value?.close();
  removeTarget.value = null;
}
async function removeCustodian() {
  // The owner role is a separate record and is never offered as a removal target.
  const target = removeTarget.value;
  if (!target || !props.data || !canManage.value || removing.value) return;
  removing.value = true;
  removeError.value = '';
  try {
    await removeApplicationDomainCustodian(props.domainId, target.id, target.role);
    emit('update:data', {
      ...props.data,
      assignments: props.data.assignments.filter((assignment) => assignment.id !== target.id),
    });
    removeDialog.value?.close();
    removeTarget.value = null;
    success.value = `${target.user.display_name} was removed as ${roleLabel(target.role ?? 'data_custodian')}.`;
    await nextTick();
    page.value = Math.min(page.value, pageCount.value);
  } catch {
    removeError.value = 'The responsibility could not be removed. Try again.';
  } finally {
    removing.value = false;
  }
}
function searchCandidates(query: string, signal?: AbortSignal) {
  // Candidate eligibility follows current server-side ownership and exact-domain assignments.
  return searchApplicationDomainCustodianCandidates(
    props.domainId,
    query,
    signal,
    assignmentRole.value,
  );
}
</script>

<template>
  <section class="custodians" aria-labelledby="custodians-title" :aria-busy="loading">
    <header class="custodians-header">
      <div class="custodians-header-copy">
        <h2 id="custodians-title">Technical responsibilities</h2>
        <p>
          Data Custodians and Data Engineers maintain Asset metadata in {{ domainName }} and
          descendants. These responsibilities do not grant underlying data access.
        </p>
      </div>
      <div v-if="canManage" class="custodian-dialog-actions">
        <button class="button" type="button" :disabled="loading" @click="openAdd()">
          <MarketplaceIcon name="users" />Add data custodian
        </button>
        <button class="button" type="button" :disabled="loading" @click="openAdd('data_engineer')">
          <MarketplaceIcon name="users" />Add data engineer
        </button>
      </div>
    </header>
    <div class="custodians-toolbar">
      <MarketplaceSearchField
        id="application-custodian-search"
        label="Search technical responsibilities"
        placeholder="Search by name or email..."
        :model-value="search"
        compact
        @update:model-value="changeSearch"
      />
      <AppSelect
        id="application-custodian-role"
        label="Role"
        :model-value="roleFilter"
        :options="roleOptions"
        size="compact"
        @update:model-value="changeRole"
      />
    </div>
    <p v-if="loading" class="custodian-state" role="status">
      Loading technical responsibilities...
    </p>
    <div v-else-if="loadError" class="custodian-state" role="alert">
      <h3>Technical responsibilities could not be loaded</h3>
      <p>Please try again to see the current application-domain contacts.</p>
      <button class="button button-secondary" type="button" @click="emit('retry')">
        Retry loading responsibilities
      </button>
    </div>
    <template v-else-if="data">
      <MarketplaceTableSurface
        class="custodian-table"
        label="Application domain technical responsibilities"
        compact
      >
        <!-- Name/email are variable; dates and the existing Remove action have bounded budgets. -->
        <caption class="sr-only">
          Application-domain responsibilities, distinct from data-domain stewardship.
        </caption>
        <colgroup>
          <col />
          <col class="custodian-table__role" />
          <col class="custodian-table__date" />
          <col class="custodian-table__action" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Role</th>
            <th scope="col">Added on</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="person in visible" :key="person.key">
            <td>
              <UserLink
                :user-id="person.user.id"
                :display-name="person.user.display_name"
                show-avatar
              /><small>{{ person.user.email }}</small>
            </td>
            <td>
              <MarketplaceStatusBadge
                :label="roleLabel(person.role)"
                :tone="person.role === 'application_domain_owner' ? 'success' : 'neutral'"
              />
            </td>
            <td>{{ formatDate(person.added) }}</td>
            <td>
              <span v-if="!person.assignment">Owner</span
              ><button
                v-else-if="canManage"
                class="button button-secondary button-danger custodian-remove"
                type="button"
                :aria-label="`Remove ${person.user.display_name} as ${roleLabel(person.role)}`"
                :disabled="removing"
                @click="openRemove(person.assignment)"
              >
                Remove
              </button>
            </td>
          </tr>
          <tr v-if="!visible.length">
            <td colspan="4">No matching people found.</td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <p v-if="!data.assignments.length" class="custodian-state">
        No technical responsibilities are currently assigned. The Application Domain Owner can
        assign technical contacts to this application domain.
      </p>
      <footer class="custodian-pagination">
        <span
          >{{ filtered.length }}
          {{ filtered.length === 1 ? 'responsibility' : 'responsibilities' }}</span
        >
        <div>
          <button
            class="button button-secondary"
            type="button"
            aria-label="Previous contacts page"
            :disabled="page <= 1"
            @click="page--"
          >
            Previous</button
          ><span>Page {{ page }} of {{ pageCount }}</span
          ><button
            class="button button-secondary"
            type="button"
            aria-label="Next contacts page"
            :disabled="page >= pageCount"
            @click="page++"
          >
            Next
          </button>
        </div>
      </footer>
    </template>
    <p v-if="success" class="custodian-success" role="status">{{ success }}</p>
    <dialog
      ref="addDialog"
      aria-labelledby="add-custodian-title"
      :aria-busy="adding"
      @cancel.prevent="closeAdd"
    >
      <form class="custodian-dialog" @submit.prevent="addCustodian">
        <h2 id="add-custodian-title">Add {{ selectedRoleLabel.toLowerCase() }}</h2>
        <p v-if="assignmentRole === 'data_engineer'">
          Maintain Asset metadata in {{ domainName }} and descendants, without underlying data
          access.
        </p>
        <p v-else>Assign technical responsibility for data infrastructure in {{ domainName }}.</p>
        <PersonSelect
          v-if="canManage"
          id="application-custodian-person"
          :model-value="selectedPerson"
          @update:model-value="selectPerson"
          label="User"
          :search="searchCandidates"
          :disabled="adding"
          :field-error="addError"
          :search-on-mount="false"
        />
        <footer class="custodian-dialog-actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="adding"
            @click="closeAdd"
          >
            Cancel</button
          ><button class="button" type="submit" :disabled="adding">
            {{ adding ? 'Adding...' : `Add ${selectedRoleLabel.toLowerCase()}` }}
          </button>
        </footer>
      </form>
    </dialog>
    <dialog
      ref="removeDialog"
      aria-labelledby="remove-custodian-title"
      :aria-busy="removing"
      @cancel.prevent="closeRemove"
    >
      <div class="custodian-dialog">
        <h2 id="remove-custodian-title">
          Remove {{ roleLabel(removeTarget?.role ?? 'data_custodian').toLowerCase() }}?
        </h2>
        <p>
          {{ removeTarget?.user.display_name }} will no longer hold this responsibility for
          {{ domainName }}.
        </p>
        <p v-if="removeError" class="custodian-error" role="alert">{{ removeError }}</p>
        <footer class="custodian-dialog-actions">
          <button
            class="button button-secondary"
            type="button"
            autofocus
            :disabled="removing"
            @click="closeRemove"
          >
            Cancel</button
          ><button
            class="button button-danger custodian-remove"
            type="button"
            :disabled="removing"
            @click="removeCustodian"
          >
            {{
              removing
                ? 'Removing...'
                : `Remove ${roleLabel(removeTarget?.role ?? 'data_custodian').toLowerCase()}`
            }}
          </button>
        </footer>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.custodians {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.custodians-header,
.custodian-pagination,
.custodian-pagination > div,
.custodian-dialog-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.custodians-header {
  align-items: start;
  gap: var(--space-5);
  margin-bottom: var(--space-4);
}
.custodians-header-copy {
  flex: 1 1 50%;
}
.custodians-header h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.custodians-header p,
.custodian-pagination,
.custodian-state,
.custodian-table small {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.custodians-header p {
  margin-top: var(--space-1);
}
.custodians-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 25%);
  align-items: end;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}
.custodian-table__role {
  width: 25%;
}
.custodian-table__date {
  width: var(--table-date-width);
}
.custodian-table__action {
  width: var(--table-action-width);
}
.custodian-table {
  position: relative;
}
.custodian-table small {
  display: block;
  margin-top: var(--space-1);
}
.custodian-pagination,
.custodian-state,
.custodian-success {
  margin-top: var(--space-4);
}
.custodian-dialog {
  display: grid;
  gap: var(--space-4);
}
/* Keep candidate results in the modal's reading order without covering its user field. */
.custodian-dialog :deep(.person-select__results) {
  position: static;
}
.custodian-dialog-actions {
  justify-content: flex-end;
}
.custodian-remove {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.custodian-remove:hover:not(:disabled) {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.custodian-error {
  color: var(--status-danger);
}
.custodian-success {
  color: var(--status-success);
}
@media (max-width: 720px) {
  .custodians {
    padding: var(--space-4);
  }
  .custodians-toolbar {
    grid-template-columns: minmax(0, 1fr);
  }
  .custodian-dialog-actions > button {
    flex: 1 1 auto;
  }
}
</style>
