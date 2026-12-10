<script setup lang="ts">
import { Sparkles } from '@lucide/vue';
import UserSelect from '../shared/UserSelect.vue';
import { computed, ref } from 'vue';
import type { User, UserIdentity } from '../../services/auth';
import type { Domain } from '../../services/domains';
import type { DataProduct } from '../../services/dataProducts';
import AppSelect from '../shared/AppSelect.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import { availableDataProductStatuses } from './dataProductStatuses';

type ProductType = DataProduct['type'];
type UpdateFrequency = DataProduct['update_frequency'];

export interface DataProductFormValue {
  data_format?: DataProduct['data_format'];
  icon: string;
  name: string;
  definition: string;
  type: ProductType | null;
  status: DataProduct['status'];
  update_frequency: UpdateFrequency | null;
  data_product_owner_id: number | null;
  domain_id: number | null;
  certification_status: boolean | null;
}

const props = defineProps<{
  domains: Domain[];
  users: UserIdentity[];
  currentUser: User;
  canEditOwner: boolean;
  canCertify?: boolean;
  hasPublicationHistory?: boolean;
  persistedStatus?: DataProduct['status'];
  saving: boolean;
  lastUpdated: string;
  mode: 'create' | 'edit';
  error?: string;
  successorMode?: boolean;
  successor?: DataProduct | null;
  submissionDisabled?: boolean;
  agentAvailable?: boolean;
  suggestingDefinition?: boolean;
  definitionSuggestionError?: string;
  definitionSuggestionMessage?: string;
}>();
const form = defineModel<DataProductFormValue>({ required: true });
const emit = defineEmits<{
  submit: [];
  cancel: [];
  suggestDefinition: [];
  formatChange: [value: 'structured' | 'unstructured'];
}>();
const submitted = ref(false);
const selectedFormat = computed(
  () =>
    (props.successorMode ? props.successor?.data_format : form.value.data_format) ?? 'structured',
);
const formatHelper = computed(() =>
  selectedFormat.value === 'structured'
    ? 'Structured data published through Unity Catalog Delta tables.'
    : 'Knowledge bundles published in Unity Catalog volumes using the Open Knowledge Format (OKF).',
);

// Inherited identity is displayed read-only; switching modes preserves independently entered fields.
const selectedDomain = computed({
  get: () => props.successor?.domain_id ?? form.value.domain_id,
  set: (value) => {
    if (!props.successorMode) form.value.domain_id = value;
  },
});
const selectedOwner = computed({
  get: () => props.successor?.data_product_owner_id ?? form.value.data_product_owner_id,
  set: (value) => {
    if (!props.successorMode) form.value.data_product_owner_id = value;
  },
});
const selectedType = computed({
  get: () => props.successor?.type ?? form.value.type,
  set: (value) => {
    if (!props.successorMode) form.value.type = value;
  },
});
const selectedFrequency = computed({
  get: () => props.successor?.update_frequency ?? form.value.update_frequency,
  set: (value) => {
    if (!props.successorMode) form.value.update_frequency = value;
  },
});
const selectedStatus = computed({
  get: () => (props.successorMode ? ('build' as const) : form.value.status),
  set: (value) => {
    if (!props.successorMode) form.value.status = value;
  },
});

// Publication requirements are enforced on save; saved products retain their lifecycle rules.
const statusOptions = computed(() => {
  const options = availableDataProductStatuses(props.persistedStatus, props.hasPublicationHistory);
  return props.mode === 'create'
    ? options.filter((option) =>
        ['ideation', 'design', 'build', 'published'].includes(option.value),
      )
    : options;
});

const typeOptions: AppSelectOption[] = [
  {
    value: 'source-system aligned',
    label: 'Source-system aligned',
    description: 'Organised around a source or application',
  },
  {
    value: 'subject-oriented',
    label: 'Subject-oriented',
    description: 'Organised around a reusable business subject',
  },
  {
    value: 'use case-specific',
    label: 'Use case-specific',
    description: 'Created for a specific business use case',
  },
];
const frequencyOptions: AppSelectOption[] = [
  { value: 'real-time', label: 'Real-time' },
  { value: 'hourly', label: 'Hourly' },
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'one-off extract', label: 'One-off extract' },
];
const domainOptions = computed<AppSelectOption<number>[]>(() =>
  props.domains.map((domain) => ({
    value: domain.id,
    label: domain.name,
    description: domain.description,
    entityType: 'data_domain' as const,
  })),
);
const ownerOptions = computed<AppSelectOption<number>[]>(() =>
  props.users.map((user) => {
    const name = [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username;
    return {
      value: user.id,
      label: name,
      description: user.username,
      avatarName: name,
      disabled: !props.canEditOwner && user.id !== props.currentUser.id,
    };
  }),
);

const errors = computed(() => ({
  name: submitted.value && !form.value.name.trim() ? 'Enter a data product name.' : '',
  definition: submitted.value && !form.value.definition.trim() ? 'Enter a definition.' : '',
  domain_id:
    submitted.value &&
    !props.successorMode &&
    !props.domains.some((domain) => domain.id === form.value.domain_id)
      ? 'Select an existing data domain.'
      : '',
  type:
    submitted.value &&
    !props.successorMode &&
    !typeOptions.some((option) => option.value === form.value.type)
      ? 'Select a data product type.'
      : '',
  status:
    submitted.value &&
    !props.successorMode &&
    !statusOptions.value.some((option) => option.value === form.value.status)
      ? 'Select a lifecycle status.'
      : '',
  update_frequency:
    submitted.value &&
    !props.successorMode &&
    !frequencyOptions.some((option) => option.value === form.value.update_frequency)
      ? 'Select an update frequency.'
      : '',
  data_product_owner_id:
    submitted.value && !props.successorMode && !form.value.data_product_owner_id
      ? 'Select an existing data product owner.'
      : '',
  certification_status:
    submitted.value && !props.successorMode && typeof form.value.certification_status !== 'boolean'
      ? 'Select a certification status.'
      : '',
}));

const valid = computed(
  () =>
    !errors.value.name &&
    !errors.value.definition &&
    !errors.value.domain_id &&
    !errors.value.type &&
    !errors.value.status &&
    !errors.value.update_frequency &&
    !errors.value.data_product_owner_id &&
    !errors.value.certification_status,
);

function submit() {
  // Wait for the editable suggestion before validating or submitting the Product.
  if (props.suggestingDefinition) return;
  submitted.value = true;
  if (valid.value) emit('submit');
}
</script>

<template>
  <!-- The editor header's Save action submits this same validated form. -->
  <form
    id="data-product-form"
    class="glossary-edit-card data-product-form"
    :class="{ 'data-product-form--create': mode === 'create' }"
    novalidate
    :aria-busy="saving"
    @submit.prevent="submit"
  >
    <header v-if="mode !== 'create'" class="glossary-edit-card__header">
      <h2>Data product details</h2>
      <p>Provide the core information for this data product.</p>
    </header>

    <slot name="creation" />
    <h2 v-if="mode === 'create'" class="data-product-form__section-title">2. Basic information</h2>
    <div class="glossary-form-grid">
      <div class="glossary-form-field">
        <label for="data-product-name">Data product name <span aria-hidden="true">*</span></label>
        <input
          id="data-product-name"
          v-model.trim="form.name"
          class="glossary-form-control"
          maxlength="255"
          autocomplete="off"
          placeholder="e.g. Customer 360"
          required
          :disabled="saving || suggestingDefinition"
          :aria-invalid="errors.name ? 'true' : undefined"
          :aria-describedby="errors.name ? 'data-product-name-error' : undefined"
        />
        <p v-if="errors.name" id="data-product-name-error" class="glossary-edit-error" role="alert">
          {{ errors.name }}
        </p>
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="data-product-domain"
          v-model="selectedDomain"
          label="Data domain"
          :options="domainOptions"
          placeholder="Select a domain"
          search-placeholder="Search domains..."
          required
          searchable
          :disabled="saving || suggestingDefinition || successorMode || !domains.length"
          :error="errors.domain_id"
        />
      </div>

      <div class="glossary-form-field glossary-form-field--full">
        <div class="editor-definition-header">
          <label for="data-product-definition">Definition <span aria-hidden="true">*</span></label>
          <button
            v-if="agentAvailable"
            class="secondary-button editor-definition-suggest"
            type="button"
            :disabled="saving || suggestingDefinition || !form.name.trim() || !selectedDomain"
            :aria-busy="suggestingDefinition"
            @click="emit('suggestDefinition')"
          >
            <Sparkles class="icon" aria-hidden="true" />
            {{ suggestingDefinition ? 'Suggesting...' : 'Suggest with AI' }}
          </button>
        </div>
        <textarea
          id="data-product-definition"
          v-model.trim="form.definition"
          class="glossary-form-control glossary-form-control--textarea"
          :rows="mode === 'create' ? 2 : 4"
          placeholder="Describe what this data product contains, its purpose and who can use it..."
          required
          :disabled="saving || suggestingDefinition"
          :aria-invalid="errors.definition ? 'true' : undefined"
          :aria-describedby="errors.definition ? 'data-product-definition-error' : undefined"
        />
        <p
          v-if="errors.definition"
          id="data-product-definition-error"
          class="glossary-edit-error"
          role="alert"
        >
          {{ errors.definition }}
        </p>
        <p v-if="definitionSuggestionError" class="glossary-edit-error" role="alert">
          {{ definitionSuggestionError }}
        </p>
        <p v-if="agentAvailable" class="data-product-form__suggestion-status" role="status">
          {{
            suggestingDefinition
              ? 'Creating a definition using the product name and data domain...'
              : definitionSuggestionMessage
          }}
        </p>
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="data-product-type"
          v-model="selectedType"
          label="Data product type"
          :options="typeOptions"
          placeholder="Select a type"
          required
          :disabled="saving || successorMode"
          :error="errors.type"
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="data-product-format"
          :model-value="selectedFormat"
          :helper-text="formatHelper"
          label="Data format"
          :options="[
            { value: 'structured', label: 'Structured' },
            { value: 'unstructured', label: 'Unstructured' },
          ]"
          required
          :disabled="saving || successorMode || hasPublicationHistory"
          @update:model-value="
            (value) => {
              if (value === 'structured' || value === 'unstructured') emit('formatChange', value);
            }
          "
        />
      </div>

      <!-- Lifecycle describes availability and remains separate from admin-only certification. -->
      <div class="glossary-form-field">
        <AppSelect
          id="data-product-status"
          v-model="selectedStatus"
          label="Lifecycle status"
          :options="statusOptions"
          required
          :disabled="saving || successorMode"
          :error="errors.status"
          :helper-text="
            hasPublicationHistory
              ? 'Published products retain their declaration history. Publish a release to revise the product.'
              : 'Publishing creates the formal ODPS declaration after validation.'
          "
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="data-product-frequency"
          v-model="selectedFrequency"
          label="Update frequency"
          :options="frequencyOptions"
          placeholder="Select update frequency"
          required
          :disabled="saving || successorMode"
          :error="errors.update_frequency"
        />
      </div>

      <div class="glossary-form-field">
        <UserSelect
          id="data-product-owner"
          v-model="selectedOwner"
          label="Data product owner"
          :options="ownerOptions"
          placeholder="Select an owner"
          search-placeholder="Search people..."
          required
          searchable
          :disabled="saving || successorMode"
          :error="errors.data_product_owner_id"
        />
      </div>

      <!-- Certification editing follows the server's capability, independently of product ownership. -->
      <fieldset
        v-if="canCertify && !successorMode"
        class="glossary-form-field certification-field"
        :aria-invalid="errors.certification_status ? 'true' : undefined"
        :aria-describedby="
          errors.certification_status ? 'data-product-certification-error' : undefined
        "
      >
        <legend>Certification status <span aria-hidden="true">*</span></legend>
        <label class="certification-option">
          <input
            v-model="form.certification_status"
            type="radio"
            name="data-product-certification"
            :value="true"
            :disabled="saving"
            required
          />
          <span>Certified (Yes)</span>
        </label>
        <label class="certification-option">
          <input
            v-model="form.certification_status"
            type="radio"
            name="data-product-certification"
            :value="false"
            :disabled="saving"
            required
          />
          <span>Not certified (No)</span>
        </label>
        <p
          v-if="errors.certification_status"
          id="data-product-certification-error"
          class="glossary-edit-error"
          role="alert"
        >
          {{ errors.certification_status }}
        </p>
      </fieldset>
      <div v-else-if="mode !== 'create'" class="glossary-form-field certification-field">
        <span>Certification status</span>
        <span class="read-only-field">{{
          !successorMode && form.certification_status ? 'Certified' : 'Not certified'
        }}</span>
      </div>

      <div v-if="mode !== 'create'" class="glossary-form-field">
        <label for="data-product-last-updated">Last updated</label>
        <div class="read-only-field" :aria-label="`Last updated: ${lastUpdated}`">
          <MarketplaceIcon name="calendar" />
          <input
            id="data-product-last-updated"
            class="glossary-form-control"
            :value="lastUpdated"
            readonly
            tabindex="-1"
          />
          <span class="sr-only">System-managed</span>
        </div>
      </div>
    </div>

    <!-- The creation summary groups metadata authors cannot change here. -->
    <dl v-if="mode === 'create'" class="data-product-form__metadata">
      <div v-if="!canCertify || successorMode">
        <dt>Certification status</dt>
        <dd>{{ !successorMode && form.certification_status ? 'Certified' : 'Not certified' }}</dd>
      </div>
      <div>
        <dt>Last updated</dt>
        <dd><MarketplaceIcon name="calendar" />{{ lastUpdated }}</dd>
      </div>
    </dl>

    <!-- Creation stages asset choices after the product's business context is entered. -->
    <div v-if="$slots.assets" class="data-product-form__assets"><slot name="assets" /></div>

    <p v-if="error" class="glossary-edit-error" role="alert">{{ error }}</p>
    <slot name="error-action" />

    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button
        class="save-button"
        type="submit"
        :disabled="saving || suggestingDefinition || submissionDisabled"
      >
        {{
          saving
            ? mode === 'create'
              ? 'Creating...'
              : 'Saving...'
            : mode === 'create'
              ? 'Create data product'
              : 'Save changes'
        }}
        <MarketplaceIcon v-if="!saving && mode !== 'create'" name="arrow" />
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>

<style scoped>
.data-product-form .glossary-form-grid {
  row-gap: var(--space-5);
}
.data-product-form__suggestion-status {
  margin: 0;
  color: var(--fg-muted);
  font-size: var(--font-size-small);
}
.data-product-form .editor-definition-suggest:not(:disabled) {
  border-color: var(--link-color);
}
/* Shorter controls and closer rows keep the independent creation form in view. */
.data-product-form.data-product-form--create {
  --form-control-height: calc(var(--space-6) + var(--space-1));
  --form-select-height: var(--form-control-height);

  padding: var(--space-4);
}
.data-product-form--create .glossary-form-grid {
  row-gap: var(--space-2);
}
.data-product-form--create .glossary-form-field {
  gap: var(--space-1);
}
.data-product-form--create :deep(.app-select) {
  gap: var(--space-1);
}
.data-product-form--create .glossary-form-control--textarea {
  min-height: var(--space-8);
  padding-block: var(--space-2);
}
.data-product-form__suggestion-status:empty {
  position: absolute;
}
.data-product-form__metadata {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-5);
  margin: var(--space-3) 0 0;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-product-form__metadata > div,
.data-product-form__metadata dd {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.data-product-form__metadata dt {
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
}
.data-product-form__metadata dd {
  margin: 0;
}
.data-product-form__metadata :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.data-product-form--create .glossary-form-actions {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
}
.data-product-form__section-title,
.data-product-form__assets {
  margin: var(--space-4) 0 var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.data-product-form__section-title {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-semibold);
}
.data-product-form--create .glossary-form-field > .glossary-edit-error {
  margin: 0;
}
.certification-field {
  min-width: 0;
  padding: 0;
  margin: 0;
  border: 0;
}
.certification-field > span:first-child,
.certification-field legend {
  padding: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.certification-field legend span {
  color: var(--link-color);
}
.certification-option {
  display: flex;
  min-height: 24px;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  cursor: pointer;
}
.certification-option input {
  width: 18px;
  height: 18px;
  flex: 0 0 18px;
  margin: 0;
  accent-color: var(--action-bg);
}
.certification-option input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.certification-field[aria-invalid='true'] legend {
  color: var(--status-danger);
}
.read-only-field {
  position: relative;
  display: flex;
  align-items: center;
}
.read-only-field > :deep(.icon) {
  position: absolute;
  left: var(--space-3);
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--fg-muted);
  pointer-events: none;
}
.read-only-field .glossary-form-control {
  padding-left: calc(var(--space-3) + var(--icon-size-control) + var(--space-2));
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  cursor: default;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
  border: 0;
}

@media (max-width: 700px) {
  .data-product-form.data-product-form--create {
    --form-control-height: var(--space-7);
  }
  .data-product-form .glossary-form-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-product-form .glossary-form-field--full {
    grid-column: auto;
  }
}
</style>
