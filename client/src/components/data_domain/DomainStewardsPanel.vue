<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import { ChevronLeft, ChevronRight, UserMinus, UserPlus } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import PersonSelect from '../shared/PersonSelect.vue';
import UserLink from '../shared/UserLink.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import {
  addDomainSteward,
  removeDomainSteward,
  searchDomainStewardCandidates,
  type DomainStewardAssignment,
  type DomainStewardPerson,
  type DomainStewards,
} from '../../services/domains';
import { ApiError } from '../../services/auth';

type StewardRole = DomainStewardAssignment['role'];
type StewardFilter = 'DOMAIN_OWNER' | StewardRole | null;

interface StewardTableItem {
  key: string;
  user: DomainStewardPerson;
  role: StewardFilter;
  createdAt: string | null;
  assignment: DomainStewardAssignment | null;
}

const props = defineProps<{
  domainId: number;
  domainName: string;
  data: DomainStewards | null;
  loading: boolean;
  loadError: boolean;
}>();

const emit = defineEmits<{
  'update:data': [data: DomainStewards];
  retry: [];
}>();

const PAGE_SIZE = 5;
const search = ref('');
const roleFilter = ref<StewardFilter>(null);
const page = ref(1);
const addDialogOpen = ref(false);
const addDialog = ref<HTMLDialogElement | null>(null);
const addPerson = ref<DomainStewardPerson | null>(null);
const addRole = ref<StewardRole | null>(null);
const addError = ref('');
const isAdding = ref(false);
const removeDialog = ref<HTMLDialogElement | null>(null);
const removeTarget = ref<DomainStewardAssignment | null>(null);
const removeError = ref('');
const isRemoving = ref(false);
const successMessage = ref('');

const canManageStewards = computed(() => props.data?.permissions.can_manage_stewards === true);
const roleFilterOptions: AppSelectOption<StewardFilter>[] = [
  { value: null, label: 'All roles' },
  { value: 'DOMAIN_OWNER', label: 'Domain owner' },
  { value: 'LEAD_DATA_STEWARD', label: 'Lead data steward' },
  { value: 'DATA_STEWARD', label: 'Data steward' },
];
const stewardRoleOptions: AppSelectOption<StewardRole | null>[] = [
  { value: null, label: 'Select a role' },
  { value: 'LEAD_DATA_STEWARD', label: 'Lead data steward' },
  { value: 'DATA_STEWARD', label: 'Data steward' },
];

const people = computed<StewardTableItem[]>(() => {
  if (!props.data) return [];
  return [
    {
      key: `owner-${props.data.domain_owner.id}`,
      user: props.data.domain_owner,
      role: 'DOMAIN_OWNER',
      createdAt: null,
      assignment: null,
    },
    ...props.data.assignments.map((assignment) => ({
      key: `assignment-${assignment.id}`,
      user: assignment.user,
      role: assignment.role,
      createdAt: assignment.created_at,
      assignment,
    })),
  ];
});

const filteredPeople = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return people.value.filter((person) => {
    const matchesRole = roleFilter.value === null || person.role === roleFilter.value;
    const matchesSearch =
      !query ||
      `${person.user.display_name} ${person.user.email}`.toLocaleLowerCase().includes(query);
    return matchesRole && matchesSearch;
  });
});
const pageCount = computed(() => Math.max(1, Math.ceil(filteredPeople.value.length / PAGE_SIZE)));
const visiblePeople = computed(() =>
  filteredPeople.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
);
const firstVisible = computed(() =>
  filteredPeople.value.length ? (page.value - 1) * PAGE_SIZE + 1 : 0,
);
const lastVisible = computed(() => Math.min(page.value * PAGE_SIZE, filteredPeople.value.length));

function roleLabel(role: StewardFilter) {
  if (role === 'DOMAIN_OWNER') return 'Domain owner';
  if (role === 'LEAD_DATA_STEWARD') return 'Lead data steward';
  return 'Data steward';
}

function formatDate(value: string | null) {
  return value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
    : '—';
}

function updateSearch(value: string) {
  search.value = value;
  page.value = 1;
}

function updateRole(value: StewardFilter) {
  roleFilter.value = value;
  page.value = 1;
}

async function openAddDialog() {
  if (!canManageStewards.value || isAdding.value || addDialogOpen.value) return;
  successMessage.value = '';
  addPerson.value = null;
  addRole.value = null;
  addError.value = '';
  addDialogOpen.value = true;
  await nextTick();
  addDialog.value?.showModal();
  addDialog.value?.querySelector<HTMLInputElement>('[role="combobox"]')?.focus();
}

function closeAddDialog() {
  if (isAdding.value) return;
  addDialog.value?.close();
  addDialogOpen.value = false;
}

async function submitAdd() {
  if (isAdding.value || !props.data || !canManageStewards.value) return;
  if (!addPerson.value || !addRole.value) {
    addError.value = 'Choose a user and a role before adding the steward.';
    return;
  }
  addError.value = '';
  isAdding.value = true;
  try {
    const assignment = await addDomainSteward(props.domainId, {
      user_id: addPerson.value.id,
      role: addRole.value,
    });
    emit('update:data', {
      ...props.data,
      assignments: [...props.data.assignments, assignment],
    });
    addDialog.value?.close();
    addDialogOpen.value = false;
    successMessage.value = `${assignment.user.display_name} was added as ${roleLabel(assignment.role)}.`;
    page.value = 1;
  } catch (cause) {
    addError.value =
      cause instanceof ApiError && cause.status === 409
        ? 'This user is already assigned to the domain.'
        : 'The steward could not be added. Try again.';
  } finally {
    isAdding.value = false;
  }
}

async function openRemoveDialog(assignment: DomainStewardAssignment) {
  if (!canManageStewards.value || isRemoving.value || removeTarget.value) return;
  successMessage.value = '';
  removeTarget.value = assignment;
  removeError.value = '';
  await nextTick();
  removeDialog.value?.showModal();
}

function closeRemoveDialog() {
  if (isRemoving.value) return;
  removeDialog.value?.close();
  removeTarget.value = null;
}

async function confirmRemove() {
  const assignment = removeTarget.value;
  if (!assignment || !props.data || isRemoving.value || !canManageStewards.value) return;
  removeError.value = '';
  isRemoving.value = true;
  try {
    await removeDomainSteward(props.domainId, assignment.id);
    emit('update:data', {
      ...props.data,
      assignments: props.data.assignments.filter((item) => item.id !== assignment.id),
    });
    removeDialog.value?.close();
    removeTarget.value = null;
    successMessage.value = `${assignment.user.display_name} was removed from ${props.domainName}.`;
    await nextTick();
    page.value = Math.min(page.value, pageCount.value);
  } catch {
    removeError.value = 'The steward could not be removed. Try again.';
  } finally {
    isRemoving.value = false;
  }
}

function searchCandidates(query: string, signal?: AbortSignal) {
  return searchDomainStewardCandidates(props.domainId, query, signal);
}
</script>

<template>
  <section class="domain-stewards">
    <header class="domain-stewards__header">
      <div class="domain-stewards__intro">
        <h2>Domain stewards</h2>
        <p>
          People assigned to support data in {{ domainName }}. Data stewards help maintain data
          quality, ensure proper usage and act as the domain point of contact.
        </p>
      </div>
      <button
        v-if="canManageStewards"
        class="button domain-stewards__add"
        type="button"
        @click="openAddDialog"
      >
        <UserPlus aria-hidden="true" />
        Add steward
      </button>
    </header>

    <div class="stewards-toolbar">
      <MarketplaceSearchField
        id="domain-stewards-search"
        label="Search domain stewards"
        placeholder="Search by name or email..."
        :model-value="search"
        compact
        @update:model-value="updateSearch"
      />
      <AppSelect
        id="domain-stewards-role"
        label="Role"
        :model-value="roleFilter"
        :options="roleFilterOptions"
        placeholder="All roles"
        size="compact"
        @update:model-value="updateRole"
      />
    </div>

    <div class="stewards-results" :aria-busy="loading">
      <div
        v-if="loading"
        class="stewards-loading"
        role="status"
        aria-label="Loading domain stewards"
      >
        <div v-for="row in 4" :key="row" class="stewards-loading__row" aria-hidden="true">
          <span class="stewards-loading__avatar" />
          <span class="stewards-loading__line" />
          <span class="stewards-loading__line" />
        </div>
      </div>
      <div v-else-if="loadError" class="stewards-error" role="alert">
        <h3>Domain stewards couldn't be loaded</h3>
        <p>There was a problem loading the people assigned to this Domain.</p>
        <button class="button button-secondary" type="button" @click="emit('retry')">Retry</button>
      </div>
      <template v-else-if="data">
        <MarketplaceTableSurface label="People assigned to this Data Domain" compact>
          <caption class="sr-only">
            People assigned as owner or data stewards for this Data Domain.
          </caption>
          <thead>
            <tr>
              <th scope="col" class="stewards-table__name">Name</th>
              <th scope="col">Role</th>
              <th scope="col">Added on</th>
              <th scope="col" class="stewards-table__actions">
                <span class="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="person in visiblePeople" :key="person.key">
              <td>
                <div class="steward-identity">
                  <span class="steward-identity__text">
                    <UserLink
                      :user-id="person.user.id"
                      :display-name="person.user.display_name"
                      show-avatar
                    />
                    <small v-if="person.user.email">{{ person.user.email }}</small>
                  </span>
                </div>
              </td>
              <td>
                <MarketplaceStatusBadge
                  class="steward-role"
                  :class="`steward-role--${person.role === 'DOMAIN_OWNER' ? 'owner' : person.role === 'LEAD_DATA_STEWARD' ? 'lead' : 'steward'}`"
                  :label="roleLabel(person.role)"
                  :tone="person.role === 'DOMAIN_OWNER' ? 'success' : 'neutral'"
                />
              </td>
              <td class="steward-added-date">{{ formatDate(person.createdAt) }}</td>
              <td class="steward-actions">
                <span v-if="person.role === 'DOMAIN_OWNER'" class="steward-owner-lock">Owner</span>
                <button
                  v-else-if="canManageStewards && person.assignment"
                  class="steward-remove-button"
                  type="button"
                  :disabled="isRemoving"
                  @click="openRemoveDialog(person.assignment)"
                >
                  <UserMinus aria-hidden="true" />
                  Remove
                </button>
              </td>
            </tr>
            <tr v-if="!visiblePeople.length">
              <td colspan="4" class="stewards-no-results">
                {{
                  people.length
                    ? 'No matching people found.'
                    : 'No people are assigned to this Domain.'
                }}
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>

        <div v-if="!data.assignments.length" class="stewards-empty">
          <p>
            No data stewards are currently assigned. Add a Lead Data Steward or Data Steward to
            support data quality, usage and governance within this Domain.
          </p>
          <button
            v-if="canManageStewards"
            class="button button-secondary"
            type="button"
            @click="openAddDialog"
          >
            Add a steward
          </button>
        </div>

        <footer class="stewards-results__footer">
          <span
            >Showing {{ firstVisible }}-{{ lastVisible }} of
            {{ filteredPeople.length }} people</span
          >
          <nav class="stewards-pagination" aria-label="Steward results pages">
            <button
              type="button"
              :disabled="page === 1"
              aria-label="Previous page"
              @click="page -= 1"
            >
              <ChevronLeft aria-hidden="true" />
            </button>
            <span class="stewards-pagination__current" aria-current="page">{{ page }}</span>
            <button
              type="button"
              :disabled="page === pageCount"
              aria-label="Next page"
              @click="page += 1"
            >
              <ChevronRight aria-hidden="true" />
            </button>
          </nav>
        </footer>
      </template>
    </div>

    <p v-if="successMessage" class="stewards-success" role="status" aria-live="polite">
      {{ successMessage }}
    </p>

    <dialog
      v-if="addDialogOpen"
      ref="addDialog"
      class="steward-dialog"
      aria-labelledby="add-steward-title"
      @cancel.prevent="closeAddDialog"
    >
      <form class="steward-dialog__form" @submit.prevent="submitAdd">
        <h2 id="add-steward-title">Add domain steward</h2>
        <p class="steward-dialog__intro">Assign a user to support data in {{ domainName }}.</p>
        <PersonSelect
          v-model="addPerson"
          id="steward-person"
          label="User"
          :search="searchCandidates"
          :disabled="isAdding"
        />
        <AppSelect
          id="steward-role"
          v-model="addRole"
          label="Role"
          :options="stewardRoleOptions"
          placeholder="Select a role"
          required
          :disabled="isAdding"
        />
        <p v-if="addError" class="steward-dialog__error" role="alert">{{ addError }}</p>
        <footer class="steward-dialog__actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="isAdding"
            @click="closeAddDialog"
          >
            Cancel
          </button>
          <button class="button" type="submit" :disabled="isAdding">
            {{ isAdding ? 'Adding...' : 'Add steward' }}
          </button>
        </footer>
      </form>
    </dialog>

    <dialog
      v-if="removeTarget"
      ref="removeDialog"
      class="steward-dialog"
      aria-labelledby="remove-steward-title"
      @cancel.prevent="closeRemoveDialog"
    >
      <div class="steward-dialog__form">
        <h2 id="remove-steward-title">Remove domain steward?</h2>
        <p class="steward-dialog__intro">
          {{ removeTarget.user.display_name }} will no longer be assigned as
          {{ roleLabel(removeTarget.role) }} for {{ domainName }}.
        </p>
        <p v-if="removeError" class="steward-dialog__error" role="alert">{{ removeError }}</p>
        <footer class="steward-dialog__actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="isRemoving"
            @click="closeRemoveDialog"
          >
            Cancel
          </button>
          <button
            class="button button-danger steward-dialog__danger"
            type="button"
            :disabled="isRemoving"
            @click="confirmRemove"
          >
            {{ isRemoving ? 'Removing...' : 'Remove steward' }}
          </button>
        </footer>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.domain-stewards {
  min-width: 0;
}
.domain-stewards__header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-5);
  margin-bottom: var(--space-4);
}
.domain-stewards__intro {
  min-width: 0;
}
.domain-stewards__intro h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
  font-weight: 700;
}
.domain-stewards__intro p {
  max-width: 900px;
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.domain-stewards__add {
  flex: 0 0 auto;
}
.domain-stewards__add :deep(svg) {
  width: 18px;
  height: 18px;
}
.stewards-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 250px;
  gap: var(--space-4);
  align-items: end;
  margin-bottom: var(--space-3);
}
.stewards-results {
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.stewards-results :deep(.marketplace-table-scroll) {
  border: 0;
  border-radius: inherit;
}
.stewards-results :deep(.marketplace-table) {
  min-width: 740px;
  table-layout: auto;
}
.stewards-results :deep(.marketplace-table th) {
  height: 48px;
  background: var(--bg-canvas);
}
.stewards-results :deep(.marketplace-table th),
.stewards-results :deep(.marketplace-table td) {
  padding: var(--space-3) var(--space-4);
  border-bottom-color: var(--border-subtle);
}
.stewards-results :deep(.marketplace-table tbody tr:hover) {
  background: var(--bg-subtle);
}
.stewards-table__name {
  width: 45%;
}
.stewards-table__actions {
  width: 150px;
  text-align: right !important;
}
.steward-identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}
.steward-identity__text {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.steward-identity__text strong,
.steward-identity__text small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.steward-identity__text strong {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.steward-identity__text small {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.stewards-results :deep(.steward-role) {
  font-weight: 600;
}
.stewards-results :deep(.steward-role--lead) {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.steward-added-date {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.steward-actions {
  text-align: right !important;
}
.steward-owner-lock {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  padding-inline: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.steward-remove-button {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid color-mix(in srgb, var(--status-danger) 35%, var(--border-default));
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--status-danger);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: 600;
  cursor: pointer;
}
.steward-remove-button svg {
  width: 16px;
  height: 16px;
}
.steward-remove-button:hover:not(:disabled) {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
}
.steward-remove-button:focus-visible,
.stewards-pagination button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.steward-remove-button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.stewards-no-results {
  height: 62px;
  color: var(--fg-secondary);
  text-align: center !important;
}
.stewards-empty {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
.stewards-empty p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.stewards-empty .button {
  min-height: 36px;
  padding: var(--space-2) var(--space-3);
}
.stewards-results__footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-4);
  min-height: 52px;
  padding: 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.stewards-pagination {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.stewards-pagination button,
.stewards-pagination__current {
  display: inline-grid;
  width: 36px;
  height: 36px;
  min-height: 36px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-primary);
}
.stewards-pagination button {
  cursor: pointer;
}
.stewards-pagination button svg {
  width: 16px;
  height: 16px;
}
.stewards-pagination__current {
  background: var(--bg-subtle);
  color: var(--brand-navigation-text);
  font-size: var(--font-size-caption);
  font-weight: 700;
}
.stewards-pagination button:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.stewards-pagination button:disabled {
  color: var(--fg-muted);
  cursor: not-allowed;
}
.stewards-success {
  margin: var(--space-3) 0 0;
  color: var(--status-success);
  font-size: var(--font-size-caption);
}
.stewards-loading {
  display: grid;
}
.stewards-loading__row {
  display: grid;
  min-height: 62px;
  grid-template-columns: 40px minmax(100px, 1fr) minmax(60px, 160px);
  align-items: center;
  gap: var(--space-3);
  padding-inline: var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.stewards-loading__avatar {
  width: 32px;
  height: 32px;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.stewards-loading__line {
  height: 12px;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.stewards-error {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  padding: var(--space-5);
}
.stewards-error h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.stewards-error p {
  margin: 0 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.steward-dialog {
  width: min(100% - 32px, 480px);
  max-width: 480px;
  max-height: min(90vh, 720px);
  padding: 0;
  overflow: visible;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.steward-dialog__form {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-5);
}
.steward-dialog__form h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.steward-dialog__intro {
  margin: calc(-1 * var(--space-3)) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}
.steward-dialog__error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.steward-dialog__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.steward-dialog__actions .button {
  min-height: 40px;
  padding: var(--space-2) var(--space-3);
}
.steward-dialog__actions .button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.steward-dialog__danger {
  /* Confirm destructive changes with the dedicated filled-action palette. */
  border-color: var(--action-danger-bg);
  background: var(--action-danger-bg);
  color: var(--action-text);
}
.steward-dialog__danger:hover:not(:disabled) {
  background: var(--action-danger-bg-hover);
}

@media (max-width: 900px) {
  .stewards-results :deep(.marketplace-table) {
    min-width: 680px;
  }
}
@media (max-width: 700px) {
  .domain-stewards__header {
    flex-direction: column;
    gap: var(--space-3);
  }
  .domain-stewards__add {
    align-self: flex-start;
  }
  .stewards-toolbar {
    grid-template-columns: 1fr;
    gap: var(--space-3);
  }
  .stewards-results :deep(.marketplace-table) {
    min-width: 650px;
  }
  .stewards-results__footer {
    align-items: flex-start;
    flex-direction: column;
    padding-block: var(--space-3);
  }
}

@media (prefers-reduced-motion: reduce) {
  .steward-remove-button {
    transition: none;
  }
}
</style>
