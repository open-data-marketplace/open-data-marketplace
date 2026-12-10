<script setup lang="ts">
import { branding } from '../../services/branding';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import RolePermissionsOverview from './RolePermissionsOverview.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import EditUserPage from './EditUserPage.vue';
import UserLink from '../shared/UserLink.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import RoleBadge from './RoleBadge.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { formatExactDateTime, formatRelativeDateTime } from '../../utils/relativeDateTime';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import {
  deleteUser,
  listManagedUsers,
  setUserDisabled,
  TECHNICAL_ROLE_LABELS,
  USER_ROLE_LABELS,
  type ManagedUser,
  type TechnicalResponsibilityRole,
  type User,
} from '../../services/auth';
import { listDomains, type Domain } from '../../services/domains';

const PAGE_SIZE = 25;

// Keep the directory state available while administrators review role grants.
const activeSection = ref('directory');
const userSections = [
  { id: 'directory', controlId: 'users-directory-tab', panelId: 'users-directory', label: 'Users' },
  {
    id: 'permissions',
    controlId: 'roles-permissions-tab',
    panelId: 'roles-permissions',
    label: 'Roles & permissions',
  },
];

defineProps<{ currentUser: User }>();
const emit = defineEmits<{ updated: [user: User] }>();
const users = ref<ManagedUser[]>([]);
const domains = ref<Domain[]>([]);
const { deletingId, deleteError, pendingRecord, request, cancel, confirm } = useConfirmedDeletion(
  users,
  deleteUser,
  (user) => `user "${user.username}"`,
);
// Keep the safer suspension option beside the irreversible deletion action.
const deleteDialog = ref<HTMLDialogElement | null>(null);
const disabling = ref(false);
const dialogBusy = computed(() => deletingId.value !== null || disabling.value);
const accountStatusMessage = ref('');
const editingUser = ref<User | null>(null);
const loading = ref(true);
const error = ref('');
const searchQuery = ref('');
const selectedRole = ref('all');
const selectedDomainId = ref('all');
const selectedAccountStatus = ref('all');
const pageOffset = ref(0);
const total = ref(0);
const catalogueTotal = ref(0);
const userResults = ref<HTMLElement | null>(null);
let focusPagination = false;
let requestNumber = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let activeRequest: AbortController | undefined;

const domainsByUser = computed(() => {
  const result = new Map<number, string[]>();
  const addDomain = (userId: number, domainName: string) => {
    const names = result.get(userId) ?? [];
    if (!names.includes(domainName)) names.push(domainName);
    result.set(userId, names);
  };
  for (const domain of domains.value) {
    addDomain(domain.functional_owner_id, domain.name);
  }
  for (const user of users.value) {
    for (const responsibility of user.roles_and_responsibilities) {
      addDomain(user.id, responsibility.domain.name);
    }
  }
  return result;
});

// Every supported platform role remains selectable even when absent from the visible page.
const roleFilterOptions = [
  { value: 'all', label: 'All roles' },
  ...Object.entries({ ...USER_ROLE_LABELS, ...TECHNICAL_ROLE_LABELS }).map(([value, label]) => ({
    value,
    label,
  })),
];

const domainFilterOptions = computed(() => [
  { value: 'all', label: 'All domains' },
  ...domains.value.map((domain) => ({
    value: String(domain.id),
    label: domain.name,
    parentValue: domain.parent_domain_id == null ? undefined : String(domain.parent_domain_id),
  })),
]);
const accountStatusFilterOptions = [
  { value: 'all', label: 'All account statuses' },
  { value: 'active', label: 'Active accounts' },
  { value: 'disabled', label: 'Disabled accounts' },
];

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  'users',
  {
    q: searchQuery,
    role: selectedRole,
    domain: selectedDomainId,
    accountStatus: selectedAccountStatus,
    offset: pageOffset,
  },
  {
    role: { values: roleFilterOptions.map(({ value }) => value) },
    accountStatus: { values: ['all', 'active', 'disabled'] },
    offset: { step: PAGE_SIZE },
  },
);

watch([searchQuery, selectedRole, selectedDomainId, selectedAccountStatus], () => {
  // Debounce typing and invalidate older results as soon as the directory query changes.
  clearTimeout(searchTimer);
  requestNumber++;
  activeRequest?.abort();
  pageOffset.value = 0;
  focusPagination = false;
  loading.value = true;
  searchTimer = setTimeout(() => {
    void loadUsers();
  }, 250);
});

function goToPage(page: number) {
  // Existing pagination controls request only the selected server page.
  if (loading.value || page < 1 || page > Math.ceil(total.value / PAGE_SIZE)) return;
  pageOffset.value = (page - 1) * PAGE_SIZE;
  focusPagination = true;
  void loadUsers();
}

async function loadUsers() {
  // Ignore stale responses when a newer search, navigation or deletion has changed the page.
  const current = ++requestNumber;
  activeRequest?.abort();
  activeRequest = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    const page = await listManagedUsers(
      {
        offset: pageOffset.value,
        limit: PAGE_SIZE,
        search: searchQuery.value.trim(),
        role: Object.prototype.hasOwnProperty.call(USER_ROLE_LABELS, selectedRole.value)
          ? (selectedRole.value as User['role'])
          : undefined,
        technicalRole: Object.prototype.hasOwnProperty.call(
          TECHNICAL_ROLE_LABELS,
          selectedRole.value,
        )
          ? (selectedRole.value as TechnicalResponsibilityRole)
          : undefined,
        domainId: selectedDomainId.value === 'all' ? undefined : Number(selectedDomainId.value),
        accountStatus:
          selectedAccountStatus.value === 'all'
            ? undefined
            : (selectedAccountStatus.value as 'active' | 'disabled'),
      },
      activeRequest.signal,
    );
    if (current !== requestNumber) return;
    total.value = page.total;
    catalogueTotal.value = page.catalogue_total;
    // Deletion elsewhere or on the last page may move the last available page backwards.
    if (pageOffset.value > 0 && pageOffset.value >= page.total) {
      pageOffset.value = Math.max(0, Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE);
      await loadUsers();
      return;
    }
    users.value = page.items;
  } catch (caught) {
    if (current === requestNumber)
      error.value = caught instanceof Error ? caught.message : 'Unable to load users.';
  } finally {
    if (current === requestNumber) {
      loading.value = false;
      // Keep keyboard navigation at the selected page after the loading state replaces its controls.
      if (!error.value && focusPagination) {
        await nextTick();
        if (current === requestNumber && focusPagination) {
          focusPagination = false;
          userResults.value?.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus();
        }
      }
    }
  }
}

onMounted(() => {
  // Domain filter options are shared across pages and need loading only once.
  void loadUsers();
  void listDomains()
    .then((items) => {
      domains.value = items;
    })
    .catch(() => {
      domains.value = [];
    });
});
onBeforeUnmount(() => {
  // A closed directory must not apply delayed searches or outstanding requests.
  clearTimeout(searchTimer);
  requestNumber++;
  activeRequest?.abort();
});

function finishEditing(user: User) {
  // Profile responses omit directory counts; preserve them alongside the saved account details.
  users.value = users.value.map((existing) =>
    existing.id === user.id ? { ...existing, ...user } : existing,
  );
  editingUser.value = null;
  emit('updated', user);
  if (searchQuery.value.trim() || selectedRole.value !== 'all' || selectedDomainId.value !== 'all')
    void loadUsers();
}

function clearFilters() {
  searchQuery.value = '';
  selectedRole.value = 'all';
  selectedDomainId.value = 'all';
  selectedAccountStatus.value = 'all';
}

function domainNamesFor(userId: number) {
  return domainsByUser.value.get(userId) ?? [];
}

async function requestDeletion(user: ManagedUser) {
  // Focus Cancel so opening a warning never preselects a destructive action.
  request(user);
  await nextTick();
  deleteDialog.value?.showModal();
}

function closeDeleteDialog() {
  // Prevent duplicate actions or dismissal while the server saves a decision.
  if (dialogBusy.value) return;
  deleteDialog.value?.close();
  cancel();
}

async function confirmDeletion() {
  // Leave failed deletions in the dialog, where suspension remains available.
  if (dialogBusy.value) return;
  if (await confirm()) {
    closeDeleteDialog();
    await loadUsers();
  }
}

async function disableInstead() {
  // Preserve this user's content and responsibilities while ending account access.
  const user = pendingRecord.value;
  if (!user || dialogBusy.value) return;
  disabling.value = true;
  deleteError.value = '';
  try {
    const updated = await setUserDisabled(user.id, true);
    users.value = users.value.map((existing) =>
      existing.id === updated.id ? { ...existing, ...updated } : existing,
    );
    accountStatusMessage.value = `${updated.username} is disabled. Content and ownership have been preserved.`;
    emit('updated', updated);
    disabling.value = false;
    closeDeleteDialog();
  } catch (caught) {
    deleteError.value = caught instanceof Error ? caught.message : 'Unable to disable this user.';
  } finally {
    disabling.value = false;
  }
}
</script>

<template>
  <EditUserPage
    v-if="editingUser"
    :user="editingUser"
    :can-edit-role="currentUser.role === 'admin'"
    :can-disable-account="editingUser.id !== currentUser.id"
    @saved="finishEditing"
    @cancel="editingUser = null"
  />
  <MarketplacePage
    as="section"
    v-else
    class="users"
    aria-labelledby="users-title"
    :aria-busy="loading"
    hero-family="user"
    background="image"
    title-id="users-title"
    breadcrumb-route="users"
    ><template #header
      ><MarketplacePageHeader
        hero-family="user"
        embedded
        variant="banner"
        title="Marketplace users"
        :description="`Manage the people who own, govern and maintain trusted data in ${branding.application_name}.`"
        title-id="users-title"
    /></template>
    <MarketplacePageNavigation
      aria-label="User administration sections"
      scope="main"
      mode="tabs"
      :items="userSections"
      :active-id="activeSection"
      @select="activeSection = $event"
    />
    <div
      v-if="activeSection === 'permissions'"
      id="roles-permissions"
      role="tabpanel"
      aria-labelledby="roles-permissions-tab"
    >
      <RolePermissionsOverview />
    </div>
    <div
      v-show="activeSection === 'directory'"
      id="users-directory"
      class="users-page"
      role="tabpanel"
      aria-labelledby="users-directory-tab"
    >
      <section class="users-toolbar" aria-label="Search and filter users">
        <MarketplaceSearchField
          id="users-search"
          v-model="searchQuery"
          label="Search users"
          :max-length="255"
          placeholder="Search users, email addresses, roles or domains..."
        />
        <div class="users-toolbar__controls">
          <MarketplaceSelectFilter
            v-model="selectedRole"
            label="Filter by role"
            :options="roleFilterOptions"
            :disabled="catalogueTotal === 0"
          />
          <MarketplaceSelectFilter
            v-model="selectedDomainId"
            label="Filter by domain"
            mode="tree"
            :options="domainFilterOptions"
            :disabled="domains.length === 0"
          />
          <MarketplaceSelectFilter
            v-model="selectedAccountStatus"
            label="Filter by account status"
            :options="accountStatusFilterOptions"
            :disabled="catalogueTotal === 0"
          />
          <span v-if="!loading && !error" class="users-count" aria-live="polite">
            {{ total }} {{ total === 1 ? 'user' : 'users' }}
          </span>
        </div>
      </section>

      <p v-if="accountStatusMessage" role="status">{{ accountStatusMessage }}</p>
      <div v-if="loading" class="users-state loading-state" role="status">
        <span class="loading-state__bar"></span>
        <span>Loading users...</span>
      </div>
      <div v-else-if="error" class="users-state">
        <p role="alert">Users could not be loaded. Please try again.</p>
        <button
          class="secondary-button"
          type="button"
          aria-label="Retry loading users"
          @click="loadUsers"
        >
          Retry
        </button>
      </div>
      <div v-else-if="!catalogueTotal" class="users-state marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No users have been added</h2>
        <p class="marketplace-empty-description">
          Add a user to assign marketplace responsibilities and ownership.
        </p>
      </div>
      <div v-else-if="!total" class="users-state marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No matching users found</h2>
        <p class="marketplace-empty-description">
          Try another search term or remove one of the filters.
        </p>
        <button class="secondary-button" type="button" @click="clearFilters">Clear filters</button>
      </div>
      <section v-else ref="userResults" class="users-results" aria-label="User results">
        <MarketplaceTableSurface label="Users table">
          <caption class="sr-only">
            Users, their email addresses, marketplace roles and responsibilities, account status,
            last login, assigned domains, and open issues assigned to each user as confirmed owner.
          </caption>
          <colgroup>
            <col class="user-name-column" />
            <col class="user-email-column" />
            <col class="user-role-column" />
            <col class="user-account-column" />
            <col class="user-last-login-column" />
            <col class="user-domain-column" />
            <col class="user-issues-column" />
            <col class="user-actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">User</th>
              <th scope="col">Email</th>
              <th scope="col">Roles &amp; responsibilities</th>
              <th scope="col">Account</th>
              <th scope="col">Last login</th>
              <th scope="col">Data Domain</th>
              <th scope="col" class="user-issue-count">Open issues</th>
              <th scope="col" class="users-actions-heading">
                <span class="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="user in users"
              :key="user.id"
              :class="{ 'user-row--disabled': user.is_disabled }"
            >
              <td>
                <UserLink :user-id="user.id" :display-name="user.username" show-avatar />
              </td>
              <td class="user-email">{{ user.email }}</td>
              <td>
                <RoleBadge :role="user.role" />
                <ul
                  v-if="user.owned_data_product_count || user.technical_responsibilities?.length"
                  class="user-scoped-roles"
                  aria-label="Scoped responsibilities"
                >
                  <!-- Ownership links to the existing collection for the person's current Products. -->
                  <li v-if="user.owned_data_product_count">
                    <strong>Data Product Owner</strong>
                    <a :href="`#users/${user.id}/data-products`">
                      {{ user.owned_data_product_count }}
                      {{ user.owned_data_product_count === 1 ? 'Data Product' : 'Data Products' }}
                    </a>
                  </li>
                  <li
                    v-for="assignment in user.technical_responsibilities"
                    :key="`${assignment.role}:${assignment.scope_id}`"
                  >
                    <strong>{{ assignment.role_label }}</strong>
                    <span>{{ assignment.scope_name }}</span>
                  </li>
                </ul>
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="user.is_disabled ? 'Disabled' : 'Active'"
                  :tone="user.is_disabled ? 'warning' : 'success'"
                  with-indicator
                />
              </td>
              <td class="user-last-login">
                <time
                  v-if="user.last_login_at"
                  :datetime="user.last_login_at"
                  :title="formatExactDateTime(user.last_login_at)"
                  :aria-label="`Last login: ${formatRelativeDateTime(user.last_login_at)} (${formatExactDateTime(user.last_login_at)})`"
                >
                  {{ formatRelativeDateTime(user.last_login_at) }}
                </time>
                <span v-else>Never</span>
              </td>
              <td>
                <span
                  v-if="domainNamesFor(user.id).length"
                  class="user-domains"
                  :title="domainNamesFor(user.id).join(', ')"
                >
                  {{ domainNamesFor(user.id)[0]
                  }}<span v-if="domainNamesFor(user.id).length > 1">
                    +{{ domainNamesFor(user.id).length - 1 }}</span
                  >
                </span>
                <span v-else class="user-domain-empty">No Data Domain assigned</span>
              </td>
              <td class="user-issue-count">{{ user.open_issue_count }}</td>
              <td class="users-actions-cell">
                <div class="user-row-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${user.username}`"
                    :disabled="deletingId !== null"
                    @click="editingUser = user"
                  />
                  <MarketplaceIconAction
                    name="trash"
                    :label="
                      deletingId === user.id
                        ? `Deleting ${user.username}`
                        : `Delete ${user.username}`
                    "
                    :title="
                      user.id === currentUser.id
                        ? 'You cannot delete your own account'
                        : currentUser.role !== 'admin'
                          ? 'Only admins can delete users'
                          : deletingId === user.id
                            ? 'Deleting...'
                            : `Delete ${user.username}`
                    "
                    :disabled="
                      deletingId !== null ||
                      user.id === currentUser.id ||
                      currentUser.role !== 'admin'
                    "
                    danger
                    @click="requestDeletion(user)"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          :offset="pageOffset"
          :count="users.length"
          :total="total"
          :page-size="PAGE_SIZE"
          singular="user"
          plural="users"
          :loading="loading"
          @page="goToPage"
        />
      </section>
      <dialog
        ref="deleteDialog"
        class="user-delete-dialog"
        aria-labelledby="delete-user-title"
        aria-describedby="delete-user-description"
        :aria-busy="dialogBusy"
        @cancel.prevent="closeDeleteDialog"
        @close="cancel"
      >
        <h2 id="delete-user-title">Delete user "{{ pendingRecord?.username }}"?</h2>
        <div id="delete-user-description">
          <p>
            Deleting this account is permanent and cannot be undone. The user will lose access.
            Deletion may remove linked account information or clear optional ownership references;
            it is blocked where records still require this user as their owner or historical actor.
          </p>
          <p>
            Disable this user instead to block sign-in and browsing while keeping their content,
            ownership and responsibilities. An administrator can re-enable the account later.
          </p>
        </div>
        <p v-if="deleteError" class="users-error" role="alert">{{ deleteError }}</p>
        <div class="dialog-actions">
          <button
            class="button button-secondary"
            type="button"
            autofocus
            :disabled="dialogBusy"
            @click="closeDeleteDialog"
          >
            Cancel
          </button>
          <button
            v-if="pendingRecord && !pendingRecord.is_disabled"
            class="button"
            type="button"
            :disabled="dialogBusy"
            @click="disableInstead"
          >
            {{ disabling ? 'Disabling...' : 'Disable user instead' }}
          </button>
          <button
            class="button button-danger user-delete-dialog__delete"
            type="button"
            :disabled="dialogBusy"
            @click="confirmDeletion"
          >
            {{ deletingId !== null ? 'Deleting...' : 'Delete user permanently' }}
          </button>
        </div>
      </dialog>
    </div></MarketplacePage
  >
</template>

<style scoped>
.user-row--disabled,
.user-row--disabled:hover {
  background: var(--status-warning-bg);
}
.user-delete-dialog {
  max-height: calc(100dvh - var(--space-6));
  overflow-y: auto;
  overflow-wrap: anywhere;
}
.user-delete-dialog .dialog-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
.user-delete-dialog p + p {
  margin-top: var(--space-3);
}
.user-delete-dialog__delete {
  border-color: var(--status-danger);
  background: var(--bg-surface);
  color: var(--status-danger);
}
.user-delete-dialog__delete:hover:not(:disabled) {
  background: var(--status-danger-bg);
}

.users {
  min-width: 0;
  padding-bottom: var(--space-9);
}

.users-page {
  overflow-x: clip;
  padding-top: var(--layout-section-gap);
}

.users-toolbar {
  margin-bottom: var(--space-4);
}
.users-toolbar__controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
.users-toolbar__controls > :deep(.owner-filter) {
  flex: 0 1 12rem;
}
.users-count {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-variant-numeric: tabular-nums;
}
.users-results {
  min-width: 0;
}
.user-name-column {
  width: 20%;
}
.user-email-column {
  width: 22%;
}
.user-scoped-roles {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}
.user-scoped-roles strong,
.user-scoped-roles span {
  display: block;
}
.user-scoped-roles span {
  color: var(--fg-secondary);
}
.user-role-column {
  width: 12%;
}
.user-account-column {
  width: 12%;
}
.user-last-login-column {
  width: 14%;
}
.user-domain-column {
  width: 16%;
}
.user-issues-column {
  width: 10%;
}
.user-issue-count {
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.user-actions-column {
  width: 112px;
}
.user-last-login {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.user-identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}
.user-identity__name {
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: 600;
}
.user-email {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.user-domains {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.user-domain-empty {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.users-actions-heading,
.users-actions-cell {
  text-align: right;
  white-space: nowrap;
}
.users-actions-heading {
  /* Keep its accessible label inside the table's scroll area on narrow screens. */
  position: relative;
}
.user-row-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.users-error {
  margin-bottom: var(--space-3);
  color: var(--status-danger);
  overflow-wrap: anywhere;
}
.users-state {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.users-state:where(:not(.marketplace-empty-panel)) {
  display: flex;
  min-height: 15rem;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-6);
}

.users-state p {
  color: var(--fg-secondary);
}
.users-state[role='status'] {
  min-height: 10rem;
  align-items: center;
}
.secondary-button {
  min-height: 42px;
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.secondary-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

@media (max-width: 720px) {
  .users {
    padding-bottom: var(--space-7);
  }
  .users-toolbar__controls {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }
  .users-toolbar__controls > :deep(.owner-filter) {
    width: 100%;
  }
  .users-count {
    justify-self: end;
  }
  .users-state:where(:not(.marketplace-empty-panel)) {
    min-height: 13rem;
    padding: var(--space-5);
  }
}
</style>
