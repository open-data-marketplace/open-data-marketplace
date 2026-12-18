<script setup lang="ts">
import { branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
import { entityForRoute } from '../shared/entityVisuals';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import UserSelect from '../shared/UserSelect.vue';
import { computed, onMounted, ref } from 'vue';
import DomainIconBadge from './DomainIconBadge.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceBrandStatement from '../shared/MarketplaceBrandStatement.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import { getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import { getDomainEditorCounts } from '../../services/domainStatistics';
import type { DomainEditorCounts } from '../../services/generated/domain_editor_counts';
import {
  getDomainStewards,
  createDomain,
  listDomains,
  updateDomain,
  type Domain,
} from '../../services/domains';
import DomainIconField from './DomainIconField.vue';
import { DEFAULT_DOMAIN_ICON } from './domainIcons';

const props = defineProps<{ currentUser: User; domain?: Domain; parentDomain?: Domain }>();
const emit = defineEmits<{ created: []; updated: []; cancel: [] }>();
const name = ref(props.domain?.name ?? '');
const description = ref(props.domain?.description ?? '');
const icon = ref(props.domain?.icon ?? DEFAULT_DOMAIN_ICON);
const ownerId = ref(props.domain?.functional_owner_id ?? props.currentUser.id);
const parentId = ref<number | null>(
  props.parentDomain?.id ?? props.domain?.parent_domain_id ?? null,
);
const parentDomains = ref<Domain[]>([]);
const loadingParents = ref(!props.parentDomain);
const parentsError = ref('');
const users = ref<UserIdentity[]>([]);
const loadingUsers = ref(true);
const usersError = ref('');
const error = ref('');
const saving = ref(false);
const formAttempted = ref(false);
const validOwner = computed(() => ownerId.value > 0);
const ownerOptions = computed<AppSelectOption<number>[]>(() =>
  users.value.map((user) => {
    const fullName = [user.firstname, user.lastname].filter(Boolean).join(' ');
    return {
      value: user.id,
      label: fullName || user.username,
      description: fullName ? user.username : undefined,
      avatarName: fullName || user.username,
      disabled:
        !props.parentDomain &&
        props.currentUser.role !== 'admin' &&
        user.id !== props.currentUser.id,
    };
  }),
);
const parentOptions = computed<AppSelectOption<number | null>[]>(() => {
  // A domain cannot be placed beneath itself or its descendants in the hierarchy.
  const children = new Map<number, number[]>();
  for (const domain of parentDomains.value) {
    if (domain.parent_domain_id == null) continue;
    const siblings = children.get(domain.parent_domain_id) ?? [];
    siblings.push(domain.id);
    children.set(domain.parent_domain_id, siblings);
  }
  const excluded = new Set<number>();
  const pending = props.domain ? [props.domain.id] : [];
  while (pending.length) {
    const id = pending.pop()!;
    if (excluded.has(id)) continue;
    excluded.add(id);
    pending.push(...(children.get(id) ?? []));
  }
  return [
    { value: null, label: 'No parent (top-level)' },
    ...(parentId.value !== null &&
    !parentDomains.value.some((domain) => domain.id === parentId.value)
      ? [{ value: parentId.value, label: `Domain #${parentId.value}` }]
      : []),
    ...parentDomains.value
      .filter((domain) => !excluded.has(domain.id))
      .map((domain) => ({
        value: domain.id,
        label: domain.name,
        entityType: 'data_domain' as const,
      })),
  ];
});

const hasChanges = computed(
  () =>
    !props.domain ||
    name.value !== props.domain.name ||
    description.value !== props.domain.description ||
    icon.value !== (props.domain.icon ?? DEFAULT_DOMAIN_ICON) ||
    ownerId.value !== props.domain.functional_owner_id ||
    parentId.value !== (props.domain.parent_domain_id ?? null),
);
const nameError = computed(() =>
  formAttempted.value && !name.value.trim() ? 'A domain name is required.' : '',
);
const ownerError = computed(() =>
  formAttempted.value && !validOwner.value ? 'Select a functional owner.' : '',
);
const breadcrumbItems = computed(() =>
  props.domain
    ? [
        { label: 'Home', href: '#discover' },
        { label: 'Domains', href: '#admin/domains' },
        { label: props.domain.name, href: `#domains/${props.domain.id}` },
        { label: 'Edit' },
      ]
    : [
        { label: 'Home', href: '#discover' },
        { label: 'Domains', href: '#admin/domains' },
        { label: 'Create domain' },
      ],
);

const inventory = ref<DomainEditorCounts>();
const stewardCount = ref<number>();
const domainInformationRows = computed(() => [
  // Inventory counts belong to the exact Domain. Neither user totals nor report dates are substitutes.
  {
    entityType: 'data_product' as const,
    label: 'Data products',
    value: inventory.value?.data_products,
  },
  {
    entityType: 'business_term' as const,
    label: 'Business terms',
    value: inventory.value?.business_terms,
  },
  { entityType: 'use_case' as const, label: 'Use cases', value: inventory.value?.use_cases },
  { icon: 'users', label: 'Stewards', value: stewardCount.value },
  { icon: 'calendar', label: 'Created on', value: undefined },
  { icon: 'calendar', label: 'Last updated', value: undefined },
]);

async function loadInventory(id: number) {
  // Missing inventory is different from a Domain with no products, terms or use cases.
  try {
    inventory.value = await getDomainEditorCounts(id);
  } catch {
    inventory.value = undefined;
  }
}

async function loadStewardCount(id: number) {
  // Only a successful assignment lookup can confirm that a Domain has no stewards.
  try {
    stewardCount.value = (await getDomainStewards(id)).assignments.length;
  } catch {
    stewardCount.value = undefined;
  }
}

const relatedLinks = [
  { label: 'View domains', href: '#domains' },
  { label: 'View data products', href: '#products' },
  { label: 'View glossary', href: '#glossary' },
];

async function loadUsers() {
  loadingUsers.value = true;
  usersError.value = '';
  try {
    users.value = await getUserIdentities([ownerId.value]);
  } catch (caught) {
    usersError.value = caught instanceof Error ? caught.message : 'Unable to load users.';
  } finally {
    loadingUsers.value = false;
  }
}

async function loadParents() {
  // Parent lookup is optional: a failed lookup must preserve the existing hierarchy when saving.
  loadingParents.value = true;
  parentsError.value = '';
  try {
    parentDomains.value = await listDomains();
  } catch {
    parentsError.value = 'Parent domains could not be loaded. Your parent selection is unchanged.';
  } finally {
    loadingParents.value = false;
  }
}

async function save() {
  formAttempted.value = true;
  if (
    saving.value ||
    loadingUsers.value ||
    loadingParents.value ||
    usersError.value ||
    !name.value.trim() ||
    !validOwner.value
  )
    return;
  saving.value = true;
  error.value = '';
  try {
    const data = {
      name: name.value,
      description: description.value,
      functional_owner_id: ownerId.value,
      icon: icon.value,
      parent_domain_id: props.parentDomain?.id ?? parentId.value,
    };
    if (props.domain) {
      await updateDomain(props.domain.id, data);
      draftGuard.markSaved();
      emit('updated');
    } else {
      await createDomain(data);
      draftGuard.markSaved();
      emit('created');
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to save domain.';
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  // Load owners and hierarchy choices independently so each lookup can be retried safely.
  void loadUsers();
  if (!props.parentDomain) void loadParents();
  // Only the administrator editor displays the private inventory counts.
  if (props.domain && !props.parentDomain && props.currentUser.role === 'admin') {
    // Show each verified fact as soon as it arrives, even if the other lookup stalls.
    void loadInventory(props.domain.id);
    void loadStewardCount(props.domain.id);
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
    name: name.value,
    description: description.value,
    icon: icon.value,
    owner: ownerId.value,
    parent: parentId.value,
  }),
  { ready: () => true, busy: () => saving.value },
);
</script>

<template>
  <section class="domain-edit-page" aria-labelledby="create-domain-title">
    <div class="domain-edit-container" :class="{ 'app-container': !parentDomain }">
      <AppBreadcrumb v-if="!parentDomain" :items="breadcrumbItems" @navigate="navigateBreadcrumb" />
      <header class="domain-edit-header">
        <DomainIconBadge :icon="icon" size="large" />
        <div class="domain-edit-heading">
          <p>
            {{
              parentDomain
                ? domain
                  ? 'Edit subdomain'
                  : 'Create new subdomain'
                : domain
                  ? 'Edit domain'
                  : 'Create new domain'
            }}
          </p>
          <component :is="parentDomain ? 'h2' : 'h1'" id="create-domain-title">
            {{ domain?.name ?? (parentDomain ? 'Create new subdomain' : 'Create new domain') }}
          </component>
          <p v-if="parentDomain" class="domain-edit-description">
            {{ domain ? 'Edit a subdomain of' : 'Create a subdomain of' }} {{ parentDomain.name }}.
            The parent domain is fixed.
          </p>
          <p v-if="!parentDomain" class="domain-edit-description">
            Update the details of this data domain. Changes help keep our marketplace accurate and
            up to date.
          </p>
        </div>
        <MarketplaceBrandStatement class="domain-edit-brand" />
      </header>

      <div
        class="domain-edit-layout"
        :class="{ 'domain-edit-layout--create': !domain || !!parentDomain }"
      >
        <section class="domain-edit-form-card" aria-labelledby="domain-details-title">
          <header class="domain-form-card-header">
            <h2 id="domain-details-title">Domain details</h2>
            <p>Basic information about this data domain.</p>
          </header>
          <form
            class="domain-edit-form"
            :aria-busy="saving"
            @invalid.capture="formAttempted = true"
            @submit.prevent="save"
          >
            <div class="domain-form-grid">
              <div class="form-field form-field--full">
                <label id="domain-icon-label">Domain icon <span aria-hidden="true">*</span></label>
                <DomainIconField
                  v-model="icon"
                  :disabled="saving"
                  aria-labelledby="domain-icon-label"
                />
              </div>

              <div class="form-field form-field--full">
                <label for="domain-name">Name <span aria-hidden="true">*</span></label>
                <input
                  id="domain-name"
                  v-model.trim="name"
                  maxlength="255"
                  required
                  :disabled="saving"
                  :aria-invalid="nameError ? 'true' : 'false'"
                  :aria-describedby="nameError ? 'domain-name-error' : undefined"
                />
                <p v-if="nameError" id="domain-name-error" class="field-error" role="alert">
                  {{ nameError }}
                </p>
              </div>

              <div class="form-field form-field--full">
                <label for="domain-description">Description</label>
                <textarea
                  id="domain-description"
                  v-model="description"
                  rows="4"
                  :disabled="saving"
                />
              </div>

              <div class="form-field">
                <UserSelect
                  id="domain-owner"
                  v-model="ownerId"
                  label="Functional owner"
                  placeholder="Select a user"
                  :options="ownerOptions"
                  searchable
                  search-placeholder="Search users..."
                  required
                  :disabled="
                    saving ||
                    loadingUsers ||
                    !!usersError ||
                    (!!domain && currentUser.role !== 'admin')
                  "
                  :error="ownerError"
                />
              </div>

              <div v-if="!parentDomain" class="form-field">
                <AppSelect
                  id="domain-parent"
                  v-model="parentId"
                  label="Parent domain"
                  :options="parentOptions"
                  placeholder="No parent (top-level)"
                  searchable
                  search-placeholder="Search domains..."
                  :disabled="saving || loadingParents || !!parentsError"
                  helper-text="Optional. Leave empty to keep this domain at the top level."
                />
                <div v-if="parentsError" class="form-message form-message--error" role="status">
                  <p>{{ parentsError }}</p>
                  <button class="secondary-button" type="button" @click="loadParents">
                    Retry loading parent domains
                  </button>
                </div>
              </div>

              <div v-if="loadingUsers" class="form-message" role="status">Loading users...</div>
              <div v-else-if="usersError" class="form-message form-message--error">
                <p role="alert">{{ usersError }}</p>
                <button class="secondary-button" type="button" @click="loadUsers">
                  Retry loading users
                </button>
              </div>
              <p v-else-if="!users.length" class="form-message">No users found.</p>
            </div>

            <p v-if="error" class="form-error" role="alert">{{ error }}</p>
            <div class="domain-form-actions">
              <button
                type="button"
                class="secondary-button"
                :disabled="saving"
                @click="draftGuard.run(() => emit('cancel'))"
              >
                Cancel
              </button>
              <button
                type="submit"
                class="save-button"
                :disabled="
                  saving ||
                  loadingUsers ||
                  loadingParents ||
                  !!usersError ||
                  !validOwner ||
                  !hasChanges
                "
              >
                {{
                  saving
                    ? domain
                      ? 'Saving...'
                      : 'Creating...'
                    : domain
                      ? 'Save changes'
                      : parentDomain
                        ? 'Create subdomain'
                        : 'Create domain'
                }}
                <MarketplaceIcon v-if="!saving" name="arrow" />
              </button>
            </div>
          </form>
        </section>

        <aside
          v-if="domain && !parentDomain"
          class="domain-edit-sidebar"
          aria-label="Domain information and related links"
        >
          <section class="domain-information-card" aria-labelledby="domain-information-title">
            <h2 id="domain-information-title">Domain information</h2>
            <ul class="domain-information-list">
              <li v-for="row in domainInformationRows" :key="row.label">
                <EntityIcon
                  v-if="row.entityType"
                  :entity-type="row.entityType"
                  size="sm"
                /><MarketplaceIcon v-else :name="row.icon" />
                <span>{{ row.label }}</span>
                <strong>{{ row.value ?? 'Unavailable' }}</strong>
              </li>
            </ul>
          </section>

          <section class="quality-card" aria-labelledby="quality-title">
            <span class="quality-icon"><MarketplaceIcon name="leaf" /></span>
            <div>
              <h2 id="quality-title">High quality data enables better decisions</h2>
              <p>
                Well defined domains help us find, trust and reuse data across
                {{ branding.organization_short_name }}.
              </p>
              <a href="#domains">Browse domains <MarketplaceIcon name="arrow" /></a>
            </div>
          </section>

          <section class="related-links-card" aria-labelledby="related-links-title">
            <h2 id="related-links-title">Related links</h2>
            <ul>
              <li v-for="link in relatedLinks" :key="link.href">
                <EntityIcon :entity-type="entityForRoute(link.href)!" size="sm" />
                <a :href="link.href">{{ link.label }}<MarketplaceIcon name="arrow" /></a>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  </section>
</template>

<style scoped>
.domain-edit-page {
  min-width: 0;
  padding-block: var(--space-4) var(--space-9);
}

.domain-edit-header {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-5);
  margin-bottom: var(--space-5);
  isolation: isolate;
}

.domain-edit-header::before {
  position: absolute;
  z-index: -1;
  inset: calc(-1 * var(--space-4)) 0 0 auto;
  width: min(55vw, 48rem);
  background: radial-gradient(ellipse at 75% 30%, var(--bg-subtle), transparent 72%);
  content: '';
  pointer-events: none;
}

.domain-edit-heading > p:first-child {
  margin-bottom: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-edit-heading :is(h1, h2) {
  margin: 0;
  color: var(--hero-heading);
  font-size: var(--font-size-page-title);
  line-height: var(--line-height-page-title);
}
.domain-edit-description {
  max-width: 48rem;
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: 1.5;
}
.domain-edit-brand {
  justify-self: end;
}

.domain-edit-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(300px, 0.95fr);
  align-items: start;
  gap: var(--space-5);
}

.domain-edit-layout--create {
  grid-template-columns: minmax(0, 1fr);
}

.domain-edit-form-card,
.domain-information-card,
.related-links-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.domain-form-card-header {
  margin-bottom: var(--space-4);
}
.domain-form-card-header h2,
.domain-information-card h2,
.related-links-card h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.35;
  font-weight: var(--font-weight-semibold);
}
.domain-form-card-header p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-edit-form {
  display: grid;
  gap: var(--space-4);
}
.domain-form-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-4);
}
.form-field {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.form-field label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.form-field label span {
  color: var(--link-color);
}

.form-field input,
.form-field textarea,
.owner-select {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}

.form-field textarea {
  min-height: 108px;
  padding-block: var(--space-3);
  resize: vertical;
  line-height: 1.5;
}
.form-field input:focus,
.form-field textarea:focus,
.owner-select:focus-within {
  border-color: var(--link-color);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.form-field input[aria-invalid='true'],
.owner-select:has(select[aria-invalid='true']) {
  border-color: var(--status-danger);
}
.field-error,
.form-error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}

.owner-select {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-3);
}
.owner-select > :deep(.owner-avatar) {
  background: var(--bg-subtle);
  color: var(--link-hover);
}
.owner-select select {
  width: 100%;
  min-width: 0;
  height: 42px;
  appearance: none;
  padding-right: var(--space-5);
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
}
.owner-select > :deep(.icon) {
  position: absolute;
  right: var(--space-3);
  width: 16px;
  height: 16px;
  pointer-events: none;
}
.form-message {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.form-message--error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  color: var(--status-danger);
}
.secondary-button,
.save-button {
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
.secondary-button:hover:not(:disabled) {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.save-button {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
}
.save-button:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.save-button :deep(.icon) {
  width: 18px;
  height: 18px;
}
.domain-form-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}

.domain-edit-sidebar {
  display: grid;
  gap: var(--space-4);
}
.domain-information-card h2,
.related-links-card h2 {
  margin-bottom: var(--space-3);
}
.domain-information-list,
.related-links-card ul {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}
.domain-information-list li {
  display: grid;
  min-height: 36px;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-information-list li :deep(.icon) {
  width: 18px;
  height: 18px;
  color: var(--link-color);
}
.domain-information-list strong {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 500;
  text-align: right;
  white-space: nowrap;
}

.quality-card {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
  border: 1px solid var(--bg-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
}
.quality-icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.quality-icon :deep(.icon) {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.quality-card h2 {
  margin: 0;
  color: var(--link-hover);
  font-size: var(--font-size-body);
  line-height: 1.35;
}
.quality-card p {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.quality-card a,
.related-links-card a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.quality-card a {
  margin-top: var(--space-3);
}
.quality-card a:hover,
.related-links-card a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.quality-card a :deep(.icon),
.related-links-card a :deep(.icon) {
  width: 16px;
  height: 16px;
}
.related-links-card li {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
  min-height: 36px;
}
.related-links-card li > :deep(.icon) {
  width: 18px;
  height: 18px;
  color: var(--fg-secondary);
}

@media (max-width: 1023px) {
  .domain-edit-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .domain-edit-sidebar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .domain-edit-brand {
    display: none;
  }
}

@media (max-width: 720px) {
  .domain-edit-page {
    padding-block: var(--space-3) var(--space-7);
  }
  .domain-edit-header {
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-3);
    margin-bottom: var(--space-4);
  }
  .domain-edit-header :deep(.domain-icon-badge--hero) {
    width: 64px;
    height: 64px;
  }
  .domain-edit-header :deep(.domain-icon-badge--hero .icon) {
    width: 30px;
    height: 30px;
  }
  .domain-edit-heading h1 {
    font-size: var(--font-size-section-title);
  }
  .domain-edit-description {
    grid-column: 1 / -1;
  }
  .domain-edit-form-card,
  .domain-information-card,
  .related-links-card {
    padding: var(--space-4);
  }
  .domain-edit-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
  .domain-form-actions {
    flex-wrap: wrap;
  }
  .domain-form-actions > button {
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
