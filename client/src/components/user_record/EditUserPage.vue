<script setup lang="ts">
import { applicationIdentityName } from '../../services/branding';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, nextTick, onMounted, ref } from 'vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceBrandStatement from '../shared/MarketplaceBrandStatement.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import { listDomains, type Domain } from '../../services/domains';
import {
  DOMAIN_RESPONSIBILITY_DESCRIPTIONS,
  DOMAIN_RESPONSIBILITY_LABELS,
  getAuthProviders,
  updateUser,
  type User,
  type UserDomainResponsibility,
} from '../../services/auth';
import RoleBadge from './RoleBadge.vue';

type ResponsibilityRole = UserDomainResponsibility['role'];

interface ResponsibilityDraft {
  key: string;
  domain: { id: number; name: string };
  role: ResponsibilityRole;
  role_label: string;
  description: string;
}

const props = withDefaults(
  defineProps<{ user: User; canEditRole: boolean; canDisableAccount?: boolean }>(),
  { canDisableAccount: true },
);
const emit = defineEmits<{ saved: [user: User]; cancel: [] }>();
const username = ref(props.user.username);
const firstname = ref(props.user.firstname);
const lastname = ref(props.user.lastname);
const email = ref(props.user.email);
const domains = ref<Domain[]>([]);
const domainsLoaded = ref(false);
const domainsError = ref('');
const role = ref(props.user.role);
// Only administrators may save account access changes; ownership is preserved.
const accountStatus = ref(props.user.is_disabled ? 'disabled' : 'enabled');
const accountStatusOptions: AppSelectOption<'enabled' | 'disabled'>[] = [
  { value: 'enabled', label: 'Active' },
  { value: 'disabled', label: 'Disabled' },
];
const accountStatusHelpText = computed(() => {
  if (props.canEditRole && !props.canDisableAccount)
    return 'You cannot disable your own account. Disabled users cannot sign in.';
  if (!props.canEditRole)
    return 'Only administrators can change account status. Disabled users cannot sign in.';
  return 'Disabled users cannot sign in. Their content, ownership and responsibilities are preserved.';
});
const assignments = ref<ResponsibilityDraft[]>(
  props.user.roles_and_responsibilities.map((assignment) => ({
    key: `${assignment.domain.id}:${assignment.role}`,
    domain: assignment.domain,
    role: assignment.role,
    role_label: assignment.role_label,
    description: assignment.description,
  })),
);
const roleDialog = ref<HTMLDialogElement | null>(null);
const dialogOpen = ref(false);
const newResponsibilityRole = ref<ResponsibilityRole | null>(null);
const newResponsibilityDomainId = ref<number | null>(null);
const assignmentError = ref('');
const assignmentStatus = ref('');
const domainOptions = computed<AppSelectOption<number | null>[]>(() =>
  domains.value.map((domain) => ({
    value: domain.id,
    label: domain.name,
    description: domain.description,
    entityType: 'data_domain' as const,
  })),
);
const responsibilityRoleOptions: AppSelectOption<ResponsibilityRole | null>[] = [
  { value: null, label: 'Select a role' },
  { value: 'steward', label: DOMAIN_RESPONSIBILITY_LABELS.steward },
  { value: 'lead_data_steward', label: DOMAIN_RESPONSIBILITY_LABELS.lead_data_steward },
  { value: 'data_domain_owner', label: DOMAIN_RESPONSIBILITY_LABELS.data_domain_owner },
];
const globalRoleOptions: AppSelectOption<User['role']>[] = [
  { value: 'guest', label: 'Guest' },
  { value: 'admin', label: 'Administrator' },
];
const duplicateResponsibility = computed(
  () =>
    newResponsibilityRole.value !== null &&
    newResponsibilityDomainId.value !== null &&
    assignments.value.some(
      (assignment) =>
        assignment.role === newResponsibilityRole.value &&
        assignment.domain.id === newResponsibilityDomainId.value,
    ),
);
const canAddResponsibility = computed(
  () =>
    props.canEditRole &&
    domainsLoaded.value &&
    newResponsibilityRole.value !== null &&
    newResponsibilityDomainId.value !== null &&
    !duplicateResponsibility.value,
);
const password = ref('');
// Credential controls stay unavailable until the server confirms local authentication is allowed.
const localPasswordEnabled = ref(false);
const confirmation = ref('');
const currentPassword = ref('');
const currentPasswordInput = ref<HTMLInputElement | null>(null);
const saving = ref(false);
const error = ref('');
const displayName = computed(
  () =>
    [firstname.value.trim(), lastname.value.trim()].filter(Boolean).join(' ') ||
    props.user.username,
);
const userName = computed(() => props.user.username);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Users', href: '#users' },
  { label: userName.value, href: `#users/${props.user.id}` },
  { label: 'Edit' },
]);

async function save() {
  // Administrators recover accounts; other users must prove their current password.
  error.value = '';
  if (
    !username.value.trim() ||
    !firstname.value.trim() ||
    !lastname.value.trim() ||
    !email.value.trim()
  )
    return;
  if (password.value !== confirmation.value) {
    error.value = 'Passwords do not match.';
    return;
  }
  if (password.value && !props.canEditRole && !currentPassword.value) {
    error.value = 'Enter your current password to change a password.';
    currentPasswordInput.value?.focus();
    return;
  }
  saving.value = true;
  try {
    const updated = await updateUser(props.user.id, {
      username: username.value,
      firstname: firstname.value,
      lastname: lastname.value,
      email: email.value,
      ...(props.canEditRole
        ? { role: role.value, is_disabled: accountStatus.value === 'disabled' }
        : {}),
      ...(props.canEditRole
        ? {
            roles_and_responsibilities: assignments.value.map((assignment) => ({
              domain_id: assignment.domain.id,
              role: assignment.role,
            })),
          }
        : {}),
      ...(localPasswordEnabled.value && password.value
        ? {
            password: password.value,
            ...(!props.canEditRole ? { current_password: currentPassword.value } : {}),
          }
        : {}),
    });
    // Drop credential drafts as soon as the server confirms the update.
    password.value = '';
    confirmation.value = '';
    currentPassword.value = '';
    draftGuard.markSaved();
    emit('saved', updated);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to save user.';
  } finally {
    saving.value = false;
  }
}

async function openAddRoleDialog() {
  assignmentError.value = '';
  newResponsibilityRole.value = null;
  newResponsibilityDomainId.value = null;
  await nextTick();
  roleDialog.value?.showModal();
  dialogOpen.value = true;
}

function closeAddRoleDialog() {
  roleDialog.value?.close();
  dialogOpen.value = false;
  assignmentError.value = '';
}

function addResponsibility() {
  assignmentError.value = '';
  if (!newResponsibilityRole.value || newResponsibilityDomainId.value === null) {
    assignmentError.value = 'Choose a role and a domain.';
    return;
  }
  if (duplicateResponsibility.value) {
    assignmentError.value = 'This responsibility is already assigned in that domain.';
    return;
  }
  const domain = domains.value.find(
    (candidate) => candidate.id === newResponsibilityDomainId.value,
  );
  if (!domain) {
    assignmentError.value = 'The selected domain is no longer available.';
    return;
  }
  const selectedRole = newResponsibilityRole.value;
  assignments.value.push({
    key: `${domain.id}:${selectedRole}`,
    domain: { id: domain.id, name: domain.name },
    role: selectedRole,
    role_label: DOMAIN_RESPONSIBILITY_LABELS[selectedRole],
    description: DOMAIN_RESPONSIBILITY_DESCRIPTIONS[selectedRole],
  });
  assignmentStatus.value = `${DOMAIN_RESPONSIBILITY_LABELS[selectedRole]} for ${domain.name} added. Save changes to apply it.`;
  closeAddRoleDialog();
}

function removeResponsibility(assignment: ResponsibilityDraft) {
  if (assignment.role === 'data_domain_owner' && isProtectedOwner(assignment)) {
    assignmentError.value = `Transfer functional ownership of ${assignment.domain.name} before removing this responsibility.`;
    return;
  }
  assignments.value = assignments.value.filter((candidate) => candidate.key !== assignment.key);
  assignmentStatus.value = `${assignment.role_label} for ${assignment.domain.name} removed. Save changes to apply it.`;
  assignmentError.value = '';
}

function isProtectedOwner(assignment: ResponsibilityDraft): boolean {
  return (
    domains.value.find((domain) => domain.id === assignment.domain.id)?.functional_owner_id ===
    props.user.id
  );
}

onMounted(async () => {
  // Provider policy is independent of directory loading, so profile administration survives configuration errors.
  void getAuthProviders()
    .then((providers) => {
      localPasswordEnabled.value = providers.local === true;
    })
    .catch(() => {
      localPasswordEnabled.value = false;
    });
  try {
    domains.value = await listDomains();
    domainsLoaded.value = true;
  } catch (caught) {
    domainsError.value = caught instanceof Error ? caught.message : 'Unable to load data domains.';
  }
});
// These editors replace their overview in place; the parent link closes that workflow without saving.
function navigateBreadcrumb(destination: string, event: MouseEvent) {
  if (destination === window.location.hash) {
    event.preventDefault();
    void draftGuard.run(() => emit('cancel'));
  }
}
const draftGuard = useUnsavedChanges(
  () => ({
    firstname: firstname.value,
    lastname: lastname.value,
    email: email.value,
    role: role.value,
    status: accountStatus.value,
    assignments: assignments.value.map((item) => ({ role: item.role, domain: item.domain.id })),
    password: password.value,
    confirmation: confirmation.value,
    currentPassword: currentPassword.value,
  }),
  { ready: () => true, busy: () => saving.value },
);
</script>

<template>
  <section class="user-edit-page" aria-labelledby="edit-title">
    <div class="app-container user-edit-container">
      <AppBreadcrumb :items="breadcrumbItems" @navigate="navigateBreadcrumb" />
      <header class="user-edit-header">
        <InitialsAvatar :name="userName" size="hero" />
        <div class="user-edit-heading">
          <p class="user-edit-header__eyebrow page-header__eyebrow">Edit user</p>
          <h1 id="edit-title" class="page-header__title">{{ userName }}</h1>
          <p class="user-edit-header__description page-header__description">
            Update the user's details and permissions in the {{ applicationIdentityName }}.
          </p>
        </div>
        <MarketplaceBrandStatement class="user-edit-brand" />
      </header>

      <form :aria-busy="saving" @submit.prevent="save">
        <div class="user-edit-layout">
          <div class="user-edit-main">
            <section class="user-edit-card" aria-labelledby="user-details-title">
              <header class="user-edit-card__header">
                <h2 id="user-details-title">Basic information</h2>
                <p>Manage the basic information for this user.</p>
              </header>
              <div class="user-form-grid">
                <div class="form-field">
                  <label for="edit-firstname">First name <span aria-hidden="true">*</span></label>
                  <input
                    id="edit-firstname"
                    v-model.trim="firstname"
                    class="form-control"
                    autocomplete="given-name"
                    maxlength="255"
                    required
                    :disabled="saving"
                  />
                </div>
                <div class="form-field">
                  <label for="edit-lastname">Last name <span aria-hidden="true">*</span></label>
                  <input
                    id="edit-lastname"
                    v-model.trim="lastname"
                    class="form-control"
                    autocomplete="family-name"
                    maxlength="255"
                    required
                    :disabled="saving"
                  />
                </div>
                <div class="form-field">
                  <label for="edit-username">Username <span aria-hidden="true">*</span></label>
                  <input
                    id="edit-username"
                    v-model.trim="username"
                    class="form-control"
                    autocomplete="username"
                    maxlength="255"
                    required
                    :disabled="saving"
                  />
                </div>
                <div class="form-field">
                  <label for="edit-email">Email <span aria-hidden="true">*</span></label>
                  <input
                    id="edit-email"
                    v-model.trim="email"
                    class="form-control"
                    type="email"
                    autocomplete="email"
                    maxlength="255"
                    required
                    :disabled="saving"
                  />
                </div>
              </div>
            </section>

            <section class="user-edit-card" aria-labelledby="marketplace-access-title">
              <header class="user-edit-card__header">
                <h2 id="marketplace-access-title">Marketplace access</h2>
                <p>Define the user's access to the {{ applicationIdentityName }}.</p>
              </header>
              <div class="form-field">
                <AppSelect
                  id="edit-role"
                  v-model="role"
                  label="Platform role"
                  :options="globalRoleOptions"
                  :disabled="saving || !canEditRole"
                  helper-text="Controls platform-level access. Domain-specific responsibilities are managed separately."
                />
              </div>
            </section>

            <section class="user-edit-card" aria-labelledby="account-settings-title">
              <header class="user-edit-card__header">
                <h2 id="account-settings-title">Account settings</h2>
                <p v-if="localPasswordEnabled">
                  <template v-if="canEditRole"
                    >As an administrator, enter and confirm a new password to reset this local
                    account. </template
                  >Leave password fields blank to keep the current password.
                </p>
              </header>
              <div v-if="localPasswordEnabled" class="user-form-grid">
                <!-- Only self-service changes require the existing password. -->
                <div v-if="password && !canEditRole" class="form-field">
                  <label for="edit-current-password">Your current password</label>
                  <div class="form-control-with-icon">
                    <MarketplaceIcon name="lock" />
                    <input
                      id="edit-current-password"
                      ref="currentPasswordInput"
                      v-model="currentPassword"
                      name="current_password"
                      type="password"
                      autocomplete="current-password"
                      aria-describedby="edit-current-password-help"
                      required
                      :disabled="saving"
                    />
                  </div>
                  <p id="edit-current-password-help" class="field-help">
                    Confirm your own password to authorize this password change.
                  </p>
                </div>
                <div class="form-field">
                  <label for="edit-password">New password (optional)</label>
                  <div class="form-control-with-icon">
                    <MarketplaceIcon name="lock" />
                    <input
                      id="edit-password"
                      v-model="password"
                      type="password"
                      autocomplete="new-password"
                      :disabled="saving"
                    />
                  </div>
                </div>
                <div class="form-field">
                  <label for="edit-confirmation">Confirm new password</label>
                  <div class="form-control-with-icon">
                    <MarketplaceIcon name="lock" />
                    <input
                      id="edit-confirmation"
                      v-model="confirmation"
                      type="password"
                      autocomplete="new-password"
                      :disabled="saving"
                    />
                  </div>
                </div>
              </div>
              <div class="form-field account-status-field">
                <AppSelect
                  id="edit-account-status"
                  v-model="accountStatus"
                  label="Account status"
                  :options="accountStatusOptions"
                  :disabled="saving || !canEditRole || !canDisableAccount"
                  :helper-text="accountStatusHelpText"
                />
              </div>
            </section>
          </div>

          <aside class="user-edit-sidebar" aria-label="User summary and responsibilities">
            <section class="user-information-card" aria-labelledby="user-information-title">
              <header class="user-information-card__header">
                <h2 id="user-information-title">User summary</h2>
                <span>ID: USR-{{ String(props.user.id).padStart(4, '0') }}</span>
              </header>
              <!-- Keep the summary focused on the identity and role being edited. -->
              <ul class="user-information-list">
                <li>
                  <MarketplaceIcon name="user" />
                  <span>Full name</span>
                  <strong>{{ displayName }}</strong>
                </li>
                <li>
                  <MarketplaceIcon name="mail" />
                  <span>Email</span>
                  <strong>{{ email }}</strong>
                </li>
                <li>
                  <MarketplaceIcon name="users" />
                  <span>Platform role</span>
                  <RoleBadge :role="role" />
                </li>
              </ul>
            </section>

            <section
              class="user-edit-card responsibilities-card"
              aria-labelledby="responsibilities-title"
            >
              <header class="responsibilities-header">
                <div>
                  <h2 id="responsibilities-title">Roles and responsibilities</h2>
                  <p>
                    Assign domain-specific roles to this user. A user can have different roles in
                    different domains.
                  </p>
                </div>
                <button
                  class="responsibility-add-button"
                  type="button"
                  :disabled="saving || !canEditRole || !domainsLoaded"
                  @click="openAddRoleDialog"
                >
                  <MarketplaceIcon name="plus" />
                  Add role
                </button>
              </header>
              <p v-if="domainsError" class="user-edit-error" role="alert">{{ domainsError }}</p>
              <p v-if="assignmentError && !dialogOpen" class="user-edit-error" role="alert">
                {{ assignmentError }}
              </p>
              <p v-if="assignmentStatus" class="responsibility-status" role="status">
                {{ assignmentStatus }}
              </p>
              <p
                v-if="!domainsLoaded && !domainsError"
                class="responsibilities-loading"
                role="status"
              >
                Loading domains...
              </p>
              <div v-if="assignments.length" class="responsibilities-table-wrap">
                <table class="responsibilities-table">
                  <thead>
                    <tr>
                      <th scope="col">Domain</th>
                      <th scope="col">Role</th>
                      <th scope="col">Description</th>
                      <th scope="col" class="actions-column">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="assignment in assignments" :key="assignment.key">
                      <td>
                        <div class="domain-cell">
                          <span class="domain-icon" aria-hidden="true">
                            <EntityIcon entity-type="data_domain" size="sm" />
                          </span>
                          <span>{{ assignment.domain.name }}</span>
                        </div>
                      </td>
                      <td>
                        <span class="responsibility-badge">{{ assignment.role_label }}</span>
                      </td>
                      <td>{{ assignment.description }}</td>
                      <td class="actions-column">
                        <button
                          class="responsibility-remove-button"
                          type="button"
                          :aria-label="`Remove ${assignment.role_label} responsibility for ${assignment.domain.name}`"
                          :disabled="
                            saving ||
                            (assignment.role === 'data_domain_owner' &&
                              (!domainsLoaded || isProtectedOwner(assignment)))
                          "
                          :title="
                            assignment.role === 'data_domain_owner' && isProtectedOwner(assignment)
                              ? 'Transfer functional ownership before removing this responsibility'
                              : undefined
                          "
                          @click="removeResponsibility(assignment)"
                        >
                          <MarketplaceIcon name="trash" />
                        </button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-else class="responsibilities-empty">
                <strong>No domain roles assigned</strong>
                <p>Add a role to assign domain-specific responsibilities to this user.</p>
                <button
                  class="responsibility-add-button"
                  type="button"
                  :disabled="saving || !canEditRole || !domainsLoaded"
                  @click="openAddRoleDialog"
                >
                  Add role
                </button>
              </div>
            </section>
          </aside>
        </div>

        <p v-if="error" class="user-edit-error" role="alert">{{ error }}</p>
        <div class="form-actions">
          <button
            type="button"
            class="cancel"
            :disabled="saving"
            @click="draftGuard.run(() => emit('cancel'))"
          >
            Cancel
          </button>
          <button
            type="submit"
            class="save-button"
            :disabled="
              saving || !username.trim() || !firstname.trim() || !lastname.trim() || !email.trim()
            "
          >
            {{ saving ? 'Saving...' : 'Save changes' }}
            <MarketplaceIcon v-if="!saving" name="arrow" />
          </button>
        </div>
      </form>

      <dialog
        ref="roleDialog"
        class="role-dialog"
        aria-modal="true"
        aria-labelledby="add-role-title"
        aria-describedby="add-role-description"
        @close="dialogOpen = false"
      >
        <div class="role-dialog__header">
          <span class="role-dialog__icon" aria-hidden="true">
            <MarketplaceIcon name="users" />
          </span>
          <div>
            <h2 id="add-role-title">Add role and responsibility</h2>
            <p id="add-role-description">Assign a domain-specific responsibility to this user.</p>
          </div>
        </div>
        <div class="role-dialog__user">
          <InitialsAvatar :name="displayName" />
          <div>
            <strong>{{ displayName }}</strong>
            <span>{{ email }}</span>
          </div>
        </div>
        <div class="form-field">
          <AppSelect
            id="new-responsibility-role"
            v-model="newResponsibilityRole"
            label="Role"
            :options="responsibilityRoleOptions"
          />
        </div>
        <div class="form-field role-dialog__domain">
          <AppSelect
            id="new-responsibility-domain"
            v-model="newResponsibilityDomainId"
            label="Domain"
            :options="domainOptions"
            :searchable="true"
            search-placeholder="Search domains..."
            :disabled="!domainsLoaded"
          />
        </div>
        <p v-if="duplicateResponsibility" class="role-dialog__error" role="alert">
          This responsibility is already assigned in that domain.
        </p>
        <p v-else-if="assignmentError && dialogOpen" class="role-dialog__error" role="alert">
          {{ assignmentError }}
        </p>
        <footer class="role-dialog__actions">
          <button class="cancel" type="button" @click="closeAddRoleDialog">Cancel</button>
          <button
            class="save-button"
            type="button"
            :disabled="!canAddResponsibility"
            @click="addResponsibility"
          >
            Add role
          </button>
        </footer>
      </dialog>
    </div>
  </section>
</template>

<style scoped>
.account-status-field {
  margin-top: var(--space-4);
}

.user-edit-page {
  min-width: 0;
  padding-bottom: var(--space-9);
}
.user-edit-header {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-5);
  margin-bottom: var(--space-5);
  isolation: isolate;
}
.user-edit-header::before {
  position: absolute;
  z-index: -1;
  inset: calc(-1 * var(--space-4)) -2rem 0 auto;
  width: min(55vw, 48rem);
  background: radial-gradient(ellipse at 75% 30%, var(--bg-subtle), transparent 72%);
  content: '';
  pointer-events: none;
}
.user-edit-heading,
.user-edit-brand {
  position: relative;
}
.user-edit-header__eyebrow {
  margin: 0 0 var(--space-1);
  color: var(--fg-secondary);
}
.user-edit-heading h1 {
  margin: 0;
  color: var(--fg-heading);
}
.user-edit-header__description {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
}
.user-edit-brand {
  justify-self: end;
}

.user-edit-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(380px, 0.95fr);
  align-items: start;
  gap: var(--space-5);
}
.user-edit-main {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}
.user-edit-card,
.user-information-card,
.related-links-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.user-edit-card__header {
  margin-bottom: var(--space-5);
}
.user-edit-card__header h2,
.user-information-card h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.35;
  font-weight: var(--font-weight-semibold);
}
.user-edit-card__header p,
.field-help {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.user-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4) var(--space-6);
}
.form-field {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: var(--space-2);
}
.form-field--half {
  grid-column: span 1;
}
.form-field label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.form-field label span {
  color: var(--link-color);
}
.form-control {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  padding: 0 var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
}
.form-control:focus-visible,
.form-control-with-icon:focus-within {
  border-color: var(--focus-ring);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.form-control:disabled {
  color: var(--fg-secondary);
}
.password-section {
  margin-top: var(--space-6);
  padding-top: var(--space-5);
  border-top: 1px solid var(--border-subtle);
}
.password-section__heading {
  margin-bottom: var(--space-4);
}
.password-section__heading h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-body);
  line-height: 1.4;
  font-weight: 700;
}
.password-section__heading p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.form-control-with-icon {
  box-sizing: border-box;
  display: flex;
  min-width: 0;
  min-height: 46px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-secondary);
}
.form-control-with-icon :deep(.icon) {
  width: 18px;
  height: 18px;
}
.form-control-with-icon input {
  width: 100%;
  min-width: 0;
  min-height: 42px;
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
}
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-6);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
.form-actions button {
  display: inline-flex;
  min-height: 46px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding-inline: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.form-actions .cancel:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.form-actions .save-button {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
}
.form-actions .save-button:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.form-actions .save-button :deep(.icon) {
  width: 18px;
  height: 18px;
}
.user-edit-error {
  margin-top: var(--space-4);
  color: var(--status-danger);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}

.user-edit-sidebar {
  display: grid;
  gap: var(--space-4);
}
.user-information-card h2,
.related-links-card h2 {
  margin-bottom: var(--space-3);
}
.user-information-card__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.user-information-card__header h2 {
  margin: 0;
}
.user-information-card__header > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.user-information-list {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}
.user-information-list li {
  display: grid;
  min-height: 36px;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.user-information-list li > :deep(.icon) {
  width: 18px;
  height: 18px;
  color: var(--link-color);
}
.user-information-list strong {
  max-width: 12rem;
  overflow: hidden;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  text-align: right;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.user-role-badge {
  display: inline-flex;
  min-height: 26px;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-hover);
  font-size: var(--font-size-badge);
  font-weight: 600;
}
.responsibilities-card {
  padding: var(--space-4);
}
.responsibilities-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.responsibilities-header h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.35;
}
.responsibilities-header p {
  max-width: 36rem;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.45;
}
.responsibility-add-button,
.responsibility-remove-button {
  display: inline-flex;
  min-height: 38px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: 600;
  cursor: pointer;
}
.responsibility-add-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.responsibility-add-button:disabled,
.responsibility-remove-button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.responsibility-add-button :deep(.icon),
.responsibility-remove-button :deep(.icon) {
  width: 16px;
  height: 16px;
}
.responsibilities-loading,
.responsibility-status {
  margin: 0 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.responsibility-status {
  color: var(--status-success);
}
.responsibilities-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.responsibilities-table {
  width: 100%;
  min-width: 520px;
  border-collapse: separate;
  border-spacing: 0;
}
.responsibilities-table th {
  padding: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  text-align: left;
  white-space: nowrap;
}
.responsibilities-table td {
  padding: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.4;
  vertical-align: middle;
}
.responsibilities-table tbody tr:last-child td {
  border-bottom: 0;
}
.domain-cell {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-weight: 600;
}
.domain-icon,
.role-dialog__icon {
  display: grid;
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  place-items: center;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.domain-icon :deep(.icon),
.role-dialog__icon :deep(.icon) {
  width: 16px;
  height: 16px;
}
.responsibility-badge {
  display: inline-flex;
  min-height: 25px;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-hover);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.actions-column {
  width: 48px;
  text-align: center;
}
.responsibility-remove-button {
  min-width: 34px;
  min-height: 34px;
  padding: var(--space-1);
  border-color: transparent;
  color: var(--status-danger);
}
.responsibility-remove-button:hover:not(:disabled) {
  background: var(--bg-subtle);
  color: var(--status-danger);
}
.responsibilities-empty {
  padding: var(--space-5) var(--space-3);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
  text-align: center;
}
.responsibilities-empty strong {
  color: var(--fg-primary);
}
.responsibilities-empty p {
  margin: var(--space-1) 0 var(--space-3);
  font-size: var(--font-size-caption);
}
.role-dialog {
  box-sizing: border-box;
  width: min(100% - 2rem, 32.5rem);
  max-width: 32.5rem;
  max-height: calc(100dvh - 2rem);
  overflow-y: auto;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-card);
}
.role-dialog__header {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}
.role-dialog__icon {
  width: 36px;
  height: 36px;
  flex-basis: 36px;
}
.role-dialog__header h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.role-dialog__header p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.role-dialog__user {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin: var(--space-4) 0;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.role-dialog__user > div:last-child {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.role-dialog__user strong,
.role-dialog__user span {
  overflow-wrap: anywhere;
}
.role-dialog__user span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.role-dialog__domain {
  margin-top: var(--space-3);
}
.role-dialog__error {
  margin: var(--space-3) 0 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.role-dialog__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}
.role-dialog__actions button {
  min-height: 42px;
  padding-inline: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: 600;
}
.role-dialog__actions .save-button {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
}
.role-dialog__actions .save-button:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.role-dialog__actions button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
@media (max-width: 1100px) {
  .user-edit-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .user-edit-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 700px) {
  .user-edit-page {
    padding-bottom: var(--space-7);
  }
  .user-edit-header {
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-3);
    margin-bottom: var(--space-4);
  }
  /* Keep decorative header paint within the narrower page gutters. */
  .user-edit-header::before {
    inset-inline-end: 0;
  }
  .user-edit-brand {
    display: none;
  }
  .user-edit-header :deep(.owner-avatar--hero) {
    width: 64px;
    height: 64px;
    font-size: var(--font-size-card-title);
  }
  .user-edit-header .user-edit-heading {
    display: contents;
  }
  .user-edit-header__eyebrow {
    grid-column: 2;
    grid-row: 1;
    align-self: end;
  }
  .user-edit-heading h1 {
    grid-column: 2;
    grid-row: 2;
    align-self: start;
    overflow-wrap: anywhere;
  }
  .user-edit-header__description {
    grid-column: 1 / -1;
    grid-row: 3;
    margin-top: 0;
    font-size: var(--font-size-small);
  }
  .user-edit-card,
  .user-information-card {
    padding: var(--space-4);
  }
  .user-form-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
  }
  .user-edit-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
  .responsibilities-header {
    flex-direction: column;
  }
  .responsibility-add-button {
    align-self: flex-start;
  }
  .role-dialog {
    padding: var(--space-4);
  }
  .role-dialog__actions {
    flex-direction: column-reverse;
  }
  .role-dialog__actions button {
    width: 100%;
  }
  .form-actions {
    flex-wrap: wrap;
  }
  .form-actions button {
    flex: 1 1 140px;
  }
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    transition-duration: 0.01ms !important;
  }
}
</style>
