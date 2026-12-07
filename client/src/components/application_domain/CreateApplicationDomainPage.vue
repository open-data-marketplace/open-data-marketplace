<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, onMounted, ref } from 'vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import UserSelect from '../shared/UserSelect.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import { getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import {
  createApplicationDomain,
  listApplicationDomains,
  updateApplicationDomain,
  type ApplicationDomain,
  type ApplicationDomainWrite,
} from '../../services/applicationDomains';

const props = defineProps<{
  currentUser: User;
  domain?: ApplicationDomain;
  initialParentId?: number | null;
}>();
const emit = defineEmits<{
  created: [domain: ApplicationDomain];
  updated: [];
  cancel: [];
}>();
// Keep the editor's draft separate from the overview until the server accepts it.
const name = ref(props.domain?.name ?? '');
const description = ref(props.domain?.description ?? '');
const ownerId = ref(props.domain?.application_domain_owner_id ?? props.currentUser.id);
const parentId = ref<number | null>(
  props.domain?.parent_application_domain_id ?? props.initialParentId ?? null,
);
const parents = ref<ApplicationDomain[]>([]);
const owner = ref<UserIdentity>();
const loading = ref(true);
const loadError = ref('');
const error = ref('');
const saving = ref(false);
const attempted = ref(false);
const canEdit = computed(
  () =>
    props.currentUser.role === 'admin' ||
    props.domain?.application_domain_owner_id === props.currentUser.id,
);
const ownerOptions = computed<AppSelectOption<number>[]>(() => {
  // Keep the selected person's name and avatar consistent with their overview identity.
  const displayName =
    owner.value?.id === ownerId.value
      ? [owner.value.firstname, owner.value.lastname].filter(Boolean).join(' ') ||
        owner.value.username
      : `User #${ownerId.value}`;
  return [{ value: ownerId.value, label: displayName, avatarName: displayName }];
});
const changed = computed(
  () =>
    !props.domain ||
    name.value !== props.domain.name ||
    description.value !== props.domain.description ||
    ownerId.value !== props.domain.application_domain_owner_id ||
    parentId.value !== (props.domain.parent_application_domain_id ?? null),
);
const nameError = computed(() =>
  attempted.value && !name.value.trim() ? 'An application domain name is required.' : '',
);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Application domains', href: '#application-domains' },
  ...(props.domain
    ? [{ label: props.domain.name, href: `#application-domains/${props.domain.id}` }]
    : []),
  { label: props.domain ? 'Edit' : 'Create application domain' },
]);
const parentOptions = computed<AppSelectOption<number | null>[]>(() => {
  // Exclude this branch and disable destinations that would push any descendant below level three.
  const hierarchy = new Map(parents.value.map((domain) => [domain.id, domain]));
  const branch = new Set<number>();
  let frontier = props.domain ? [props.domain.id] : [];
  let height = 0;
  while (frontier.length) {
    frontier.forEach((id) => branch.add(id));
    height += 1;
    frontier = parents.value
      .filter(
        (domain) =>
          domain.parent_application_domain_id != null &&
          frontier.includes(domain.parent_application_domain_id) &&
          !branch.has(domain.id),
      )
      .map((domain) => domain.id);
  }
  height = Math.max(height, 1);
  return [
    { value: null, label: 'No parent (top-level)' },
    ...parents.value
      .filter((domain) => !branch.has(domain.id))
      .map((domain) => {
        let ancestor: ApplicationDomain | undefined = domain;
        const seen = new Set<number>();
        while (ancestor && !seen.has(ancestor.id)) {
          seen.add(ancestor.id);
          ancestor = hierarchy.get(ancestor.parent_application_domain_id ?? -1);
        }
        const disabled = !!ancestor || seen.size + height > 3;
        return {
          value: domain.id,
          label: domain.name,
          disabled,
          description: disabled ? 'Would exceed the three-level hierarchy' : undefined,
        };
      }),
  ];
});

async function loadChoices() {
  // A failed lookup blocks saving so an existing owner or parent is never silently lost.
  loading.value = true;
  loadError.value = '';
  try {
    const [domains, people] = await Promise.all([
      listApplicationDomains(),
      getUserIdentities([ownerId.value]),
    ]);
    parents.value = domains;
    owner.value = people.find((person) => person.id === ownerId.value);
  } catch {
    loadError.value = 'Owner and parent choices could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}

async function save() {
  // Leave a rejected draft editable, and only close the form after a successful save.
  attempted.value = true;
  if (
    !canEdit.value ||
    saving.value ||
    loading.value ||
    loadError.value ||
    !name.value.trim() ||
    ownerId.value <= 0
  )
    return;
  saving.value = true;
  error.value = '';
  const data: ApplicationDomainWrite = {
    name: name.value.trim(),
    description: description.value,
    application_domain_owner_id: ownerId.value,
    parent_application_domain_id: parentId.value,
  };
  try {
    if (props.domain) {
      await updateApplicationDomain(props.domain.id, data);
      draftGuard.markSaved();
      emit('updated');
    } else {
      const domain = await createApplicationDomain(data);
      draftGuard.markSaved();
      emit('created', domain);
    }
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'Application domain could not be saved.';
  } finally {
    saving.value = false;
  }
}

onMounted(loadChoices);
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
    owner: ownerId.value,
    parent: parentId.value,
  }),
  { ready: () => true, busy: () => saving.value },
);
</script>

<template>
  <MarketplacePage
    as="section"
    class="application-domain-editor"
    aria-labelledby="application-domain-edit-title"
    hero-family="application-domain"
    :breadcrumbs="breadcrumbItems"
    @breadcrumb-navigate="navigateBreadcrumb"
    ><template #header
      ><MarketplacePageHeader
        embedded
        hero-family="application-domain"
        :eyebrow="domain ? 'Edit application domain' : 'Create application domain'"
        :title="domain?.name ?? 'Create application domain'"
        description="Describe the field, industry or area of activity this software serves."
        title-id="application-domain-edit-title"
        with-leading
      >
        <template #leading
          ><EntityIconBadge entity-type="application_domain" size="large"
        /></template> </MarketplacePageHeader
    ></template>

    <section
      class="application-domain-form-card"
      aria-labelledby="application-domain-details-title"
    >
      <h2 id="application-domain-details-title">Application domain details</h2>
      <p class="form-introduction">
        Basic information, accountability and position in the hierarchy.
      </p>
      <p v-if="!canEdit" role="alert">You cannot manage this application domain.</p>
      <form
        v-else
        :aria-busy="loading || saving"
        @invalid.capture="attempted = true"
        @submit.prevent="save"
      >
        <div class="application-domain-field">
          <label for="application-domain-name">Name <span aria-hidden="true">*</span></label>
          <input
            id="application-domain-name"
            v-model.trim="name"
            required
            maxlength="255"
            :disabled="saving"
            :aria-invalid="!!nameError"
            :aria-describedby="nameError ? 'application-domain-name-error' : undefined"
          />
          <p v-if="nameError" id="application-domain-name-error" class="field-error" role="alert">
            {{ nameError }}
          </p>
        </div>
        <div class="application-domain-field">
          <label for="application-domain-description">Description</label>
          <textarea
            id="application-domain-description"
            v-model="description"
            rows="4"
            :disabled="saving"
          />
        </div>
        <div class="application-domain-field">
          <UserSelect
            id="application-domain-owner"
            v-model="ownerId"
            label="Application domain owner"
            :options="ownerOptions"
            required
            :disabled="
              saving || loading || !!loadError || (!!domain && currentUser.role !== 'admin')
            "
          />
        </div>
        <div class="application-domain-field">
          <AppSelect
            id="application-domain-parent"
            v-model="parentId"
            label="Parent application domain"
            :options="parentOptions"
            searchable
            search-placeholder="Search application domains..."
            :disabled="saving || loading || !!loadError"
            helper-text="Optional. Application domains can be at most three levels deep."
          />
        </div>
        <p v-if="loading" role="status">Loading owner and parent choices...</p>
        <div v-if="loadError" class="form-feedback" role="alert">
          <p>{{ loadError }}</p>
          <button type="button" class="button button-secondary" @click="loadChoices">
            Retry loading choices
          </button>
        </div>
        <p v-if="error" class="field-error" role="alert">{{ error }}</p>
        <div class="application-domain-form-actions">
          <button
            type="button"
            class="button button-secondary"
            :disabled="saving"
            @click="draftGuard.run(() => emit('cancel'))"
          >
            Cancel
          </button>
          <button
            type="submit"
            class="button button-primary"
            :disabled="saving || loading || !!loadError || !changed || ownerId <= 0"
          >
            {{ saving ? 'Saving...' : domain ? 'Save changes' : 'Create application domain' }}
          </button>
        </div>
      </form>
    </section>
  </MarketplacePage>
</template>

<style scoped>
.application-domain-editor {
  padding-bottom: var(--space-9);
}
.application-domain-form-card {
  max-width: var(--editor-form-max-width);
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.application-domain-form-card h2 {
  font-size: var(--font-size-card-title);
}
.form-introduction {
  margin-block: var(--space-1) var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.application-domain-form-card form,
.application-domain-field,
.form-feedback {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.application-domain-form-card form {
  gap: var(--space-4);
}
.application-domain-field label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.application-domain-field input,
.application-domain-field textarea {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.application-domain-field textarea {
  min-height: var(--form-textarea-height);
  resize: vertical;
}
.application-domain-field input:focus-visible,
.application-domain-field textarea:focus-visible {
  border-color: var(--link-color);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.field-error {
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
.application-domain-form-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
}
@media (max-width: 720px) {
  .application-domain-form-card {
    padding: var(--space-4);
  }
  .application-domain-form-actions > button {
    flex: 1 1 auto;
    white-space: normal;
  }
}
</style>
