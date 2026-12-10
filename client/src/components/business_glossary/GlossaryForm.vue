<script setup lang="ts">
import UserSelect from '../shared/UserSelect.vue';
import { computed } from 'vue';
import type { User, UserIdentity } from '../../services/auth';
import type { Domain } from '../../services/domains';
import type { Glossary } from '../../services/glossaries';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

export interface GlossaryFormValue {
  is_collection?: boolean;
  name: string;
  description: string;
  domain_id: number;
  glossary_owner_id: number;
  glossary_parent_id: number | null;
  status: 'public' | 'private';
  allow_incoming_cross_glossary_relationships: boolean;
  allow_outgoing_cross_glossary_relationships: boolean;
}

const props = defineProps<{
  modelValue: GlossaryFormValue;
  domains: Domain[];
  users: UserIdentity[];
  parentOptions: Glossary[];
  currentUser: User;
  canEditOwner: boolean;
  canSubmit: boolean;
  saving: boolean;
  loading: boolean;
  choicesError?: string;
  error?: string;
  mode: 'create' | 'edit';
  collectionContext?: boolean;
  descriptionRequired: boolean;
}>();

const emit = defineEmits<{
  'update:modelValue': [value: GlossaryFormValue];
  submit: [];
  cancel: [];
  retry: [];
}>();

// Collection authoring uses Business layer language while Glossary authoring keeps its established wording.
const containerName = computed(() => (props.collectionContext ? 'Collection' : 'glossary'));
const containerPlural = computed(() => (props.collectionContext ? 'Collections' : 'glossaries'));
const conceptNames = computed(() =>
  props.collectionContext ? 'business objects and attributes' : 'business terms',
);

function updateField<Key extends keyof GlossaryFormValue>(key: Key, value: GlossaryFormValue[Key]) {
  emit('update:modelValue', { ...props.modelValue, [key]: value });
}

const name = computed({
  get: () => props.modelValue.name,
  set: (value) => updateField('name', value),
});
const description = computed({
  get: () => props.modelValue.description,
  set: (value) => updateField('description', value),
});
const domainId = computed({
  get: () => props.modelValue.domain_id,
  set: (value) => updateField('domain_id', value),
});
const ownerId = computed({
  get: () => props.modelValue.glossary_owner_id,
  set: (value) => updateField('glossary_owner_id', value),
});
const parentId = computed({
  get: () => props.modelValue.glossary_parent_id,
  set: (value) => updateField('glossary_parent_id', value),
});
const status = computed({
  get: () => props.modelValue.status,
  set: (value) => updateField('status', value),
});
const domainOptions = computed<AppSelectOption<number>[]>(() =>
  props.domains.map((domain) => ({
    value: domain.id,
    label: domain.name,
    description: domain.description,
    entityType: 'data_domain' as const,
  })),
);
const ownerOptions = computed<AppSelectOption<number>[]>(() =>
  props.users.map((user) => ({
    value: user.id,
    label: user.username,
    avatarName: [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
    disabled: !props.canEditOwner && user.id !== props.currentUser.id,
  })),
);
const parentSelectOptions = computed<AppSelectOption<number | null>[]>(() => [
  { value: null, label: 'None' },
  ...props.parentOptions.map((parent) => ({
    value: parent.id,
    label: parent.name,
    description: parent.description,
  })),
]);
const statusOptions = computed<AppSelectOption<GlossaryFormValue['status']>[]>(() => [
  // Public includes draft terms; Private limits reads to the owner, domain governance and admins.
  { value: 'public', label: 'Public', description: 'Readable by all signed-in users.' },
  {
    value: 'private',
    label: 'Private',
    description: `Restricted ${containerName.value} access.`,
  },
]);
</script>

<template>
  <form class="glossary-edit-card" :aria-busy="saving || loading" @submit.prevent="emit('submit')">
    <header class="glossary-edit-card__header">
      <h2>{{ collectionContext ? 'Collection details' : 'Glossary details' }}</h2>
      <p>
        {{
          collectionContext
            ? 'Manage the information and ownership for this Collection.'
            : mode === 'create'
              ? 'Add the core information and ownership for this glossary.'
              : 'Manage the core information and ownership of this glossary.'
        }}
      </p>
    </header>

    <div class="glossary-form-grid">
      <div class="glossary-form-field glossary-form-field--full">
        <label for="glossary-name"
          >{{ collectionContext ? 'Collection name' : 'Glossary name' }}
          <span aria-hidden="true">*</span></label
        >
        <input
          id="glossary-name"
          v-model.trim="name"
          class="glossary-form-control"
          maxlength="255"
          autocomplete="off"
          required
          :disabled="saving || loading"
        />
      </div>

      <div class="glossary-form-field glossary-form-field--full">
        <label for="glossary-description">
          Description
          <span v-if="descriptionRequired" aria-hidden="true">*</span>
        </label>
        <textarea
          id="glossary-description"
          v-model="description"
          class="glossary-form-control glossary-form-control--textarea"
          rows="4"
          :required="descriptionRequired"
          :disabled="saving || loading"
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="glossary-domain"
          v-model="domainId"
          label="Domain"
          placeholder="Select a domain"
          :options="domainOptions"
          required
          :disabled="saving || loading || !domains.length"
        />
      </div>

      <div class="glossary-form-field">
        <UserSelect
          id="glossary-owner"
          v-model="ownerId"
          label="Owner"
          placeholder="Select an owner"
          :options="ownerOptions"
          required
          :disabled="saving || loading || !canEditOwner"
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="glossary-parent"
          v-model="parentId"
          :label="`Parent ${containerName} (optional)`"
          placeholder="None"
          :options="parentSelectOptions"
          :disabled="saving || loading"
        />
      </div>

      <div class="glossary-form-field glossary-form-field--half">
        <AppSelect
          id="glossary-status"
          v-model="status"
          label="Status"
          :options="statusOptions"
          :disabled="saving || loading"
        />
      </div>

      <fieldset
        class="glossary-form-field glossary-form-field--full glossary-relationship-settings"
      >
        <legend>Relationships with other {{ containerPlural }}</legend>
        <label class="glossary-relationship-settings__option" for="glossary-allow-incoming">
          <input
            id="glossary-allow-incoming"
            type="checkbox"
            :checked="modelValue.allow_incoming_cross_glossary_relationships"
            :disabled="saving || loading"
            aria-describedby="glossary-allow-incoming-help"
            @change="
              updateField(
                'allow_incoming_cross_glossary_relationships',
                ($event.target as HTMLInputElement).checked,
              )
            "
          />
          <span>
            <strong>Allow incoming relationships from other {{ containerPlural }}</strong>
            <small id="glossary-allow-incoming-help">
              Makes the {{ conceptNames }} in this {{ containerName }} available as targets for
              relationships created from other {{ containerPlural }}.
            </small>
          </span>
        </label>
        <label class="glossary-relationship-settings__option" for="glossary-allow-outgoing">
          <input
            id="glossary-allow-outgoing"
            type="checkbox"
            :checked="modelValue.allow_outgoing_cross_glossary_relationships"
            :disabled="saving || loading"
            aria-describedby="glossary-allow-outgoing-help"
            @change="
              updateField(
                'allow_outgoing_cross_glossary_relationships',
                ($event.target as HTMLInputElement).checked,
              )
            "
          />
          <span>
            <strong>Allow outgoing relationships to other {{ containerPlural }}</strong>
            <small id="glossary-allow-outgoing-help">
              Allows {{ conceptNames }} in this {{ containerName }} to create relationships to
              {{ collectionContext ? 'objects and attributes' : 'terms' }} in other
              {{ containerPlural }} that accept incoming relationships.
            </small>
          </span>
        </label>
      </fieldset>
    </div>

    <div v-if="loading" class="glossary-form-message" role="status">
      Loading domains, users and {{ containerPlural }}...
    </div>
    <div v-else-if="choicesError" class="glossary-form-message glossary-form-message--error">
      <p role="alert">{{ choicesError }}</p>
      <button class="secondary-button" type="button" @click="emit('retry')">
        Retry loading choices
      </button>
    </div>
    <p v-else-if="!domains.length" class="glossary-form-message">No domains exist.</p>
    <p v-else-if="!users.length" class="glossary-form-message">No users found.</p>
    <p v-if="error" class="glossary-edit-error" role="alert">{{ error }}</p>

    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button class="save-button" type="submit" :disabled="!canSubmit">
        {{
          saving
            ? mode === 'create'
              ? 'Creating...'
              : 'Saving...'
            : mode === 'create'
              ? collectionContext
                ? 'Create Collection'
                : 'Create glossary'
              : 'Save changes'
        }}
        <MarketplaceIcon v-if="!saving" name="arrow" />
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.glossary-relationship-settings {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.glossary-relationship-settings legend {
  margin-bottom: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.glossary-relationship-settings__option {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  cursor: pointer;
}
.glossary-relationship-settings__option input {
  margin-top: var(--space-1);
}
.glossary-relationship-settings__option span {
  display: grid;
  gap: var(--space-1);
}
.glossary-relationship-settings__option strong {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.glossary-relationship-settings__option small {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>
