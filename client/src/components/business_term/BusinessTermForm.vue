<script setup lang="ts">
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import UserSelect from '../shared/UserSelect.vue';
import { Sparkles } from '@lucide/vue';
import { computed, ref, watch } from 'vue';
import type { User, UserIdentity } from '../../services/auth';
import type { BusinessTerm, TermProperty } from '../../services/businessTerms';
import { searchBusinessTermParents } from '../../services/businessTerms';
import type { Glossary } from '../../services/glossaries';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';

const agentAvailable = useAgentAvailability();

const props = defineProps<{
  mode: 'create' | 'edit';
  definitionOnly?: boolean;
  collectionContext?: boolean;
  term?: BusinessTerm;
  glossaries: Glossary[];
  users: UserIdentity[];
  currentUser: User;
  canEditOwner: boolean;
  canPublish?: boolean;
  loading: boolean;
  saving: boolean;
  canSubmit: boolean;
  glossaryError: string;
  ownerError: string;
  error: string;
  suggesting?: boolean;
  suggestionError?: string;
  suggestionMessage?: string;
}>();
// A single choice makes Object and Attribute mutually exclusive and allows returning to a general Term.
const kind = defineModel<NonNullable<BusinessTerm['kind']>>('kind', { default: 'business_term' });
const kindOptions = [
  { value: 'business_term', label: 'Business Term' },
  { value: 'business_object', label: 'Business Object' },
  { value: 'business_attribute', label: 'Business Attribute' },
];
const glossaryId = defineModel<number | null>('glossaryId', { required: true });
const parentId = defineModel<number | null>('parentId', { required: true });
const name = defineModel<string>('name', { required: true });
const definition = defineModel<string>('definition', { required: true });
const status = defineModel<'draft' | 'published'>('status', { required: true });
const ownerId = defineModel<number | null>('ownerId', { required: true });
const properties = defineModel<TermProperty[]>('properties', { default: () => [] });
const changeReason = defineModel<string>('changeReason', { default: '' });
const emit = defineEmits<{ submit: []; suggestDefinition: [] }>();
const submitted = ref(false);
const parentOptions = computed<AppSelectOption<number | null>[]>(() =>
  props.term?.parent
    ? [
        {
          value: props.term.parent.id,
          label: props.term.parent.name,
          entityType: 'business_term',
        },
      ]
    : [],
);
const parentSearch = async (query: string, signal?: AbortSignal) => {
  if (glossaryId.value === null) return [];
  const results = await searchBusinessTermParents(
    glossaryId.value,
    query,
    props.mode === 'edit' ? props.term?.id : undefined,
    signal,
  );
  return results.map((result) => ({
    value: result.id,
    label: result.name,
    description: result.definition_preview,
    entityType: 'business_term' as const,
  }));
};

const statusOptions = computed<AppSelectOption[]>(() => [
  { value: 'draft', label: 'Draft' },
  // Authorised publishers can release the first revision directly from creation.
  { value: 'published', label: 'Published', disabled: props.canPublish !== true },
]);
const glossaryOptions = computed<AppSelectOption<number>[]>(() =>
  props.glossaries.map((glossary) => ({
    value: glossary.id,
    label: glossary.name,
    description: glossary.description,
    entityType: 'glossary' as const,
  })),
);
const ownerOptions = computed<AppSelectOption<number>[]>(() =>
  props.users.map((user) => {
    const displayName = [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username;
    return {
      value: user.id,
      label: displayName,
      description: user.username,
      avatarName: displayName,
      disabled: !props.canEditOwner && user.id !== props.currentUser.id,
    };
  }),
);

const errors = computed(() => ({
  glossary_id:
    submitted.value && !props.glossaries.some((glossary) => glossary.id === glossaryId.value)
      ? 'Select an existing glossary.'
      : '',
  name: submitted.value && !name.value.trim() ? 'A business term name is required.' : '',
  definition: submitted.value && !definition.value.trim() ? 'A definition is required.' : '',
  status:
    submitted.value && !statusOptions.value.some((option) => option.value === status.value)
      ? 'Select a publication status.'
      : '',
  business_term_owner_id:
    submitted.value && !ownerId.value ? 'Select an existing business term owner.' : '',
}));
const propertyError = computed(() =>
  submitted.value && properties.value.some((property) => !property.name.trim())
    ? 'Every property needs a name.'
    : '',
);
const valid = computed(() => !propertyError.value && !Object.values(errors.value).some(Boolean));

watch(
  glossaryId,
  (nextGlossaryId, previousGlossaryId) => {
    if (nextGlossaryId !== previousGlossaryId) parentId.value = null;
  },
  { flush: 'sync' },
);

function addProperty() {
  properties.value = [...properties.value, { name: '', value: '' }];
}

function removeProperty(index: number) {
  properties.value = properties.value.filter((_, position) => position !== index);
}

function submit() {
  submitted.value = true;
  if (valid.value && props.canSubmit && !props.saving && !props.suggesting) emit('submit');
}

function saveAsDraft() {
  status.value = 'draft';
  submit();
}

defineExpose({ submit, saveAsDraft });
</script>

<template>
  <form
    class="business-term-form"
    :class="{ 'business-term-form--compact': mode === 'edit' }"
    :aria-busy="loading || saving"
    novalidate
    @submit.prevent="submit"
  >
    <section
      class="glossary-edit-card business-term-form-card"
      aria-labelledby="business-term-details-title"
    >
      <header class="glossary-edit-card__header">
        <h2 id="business-term-details-title">
          {{ collectionContext ? 'Business layer details' : 'Business term details' }}
        </h2>
        <p v-if="mode !== 'edit'">Provide the key information for this business term.</p>
      </header>

      <p
        v-if="mode === 'edit' && term?.published_revision_id && !definitionOnly"
        class="business-term-draft-note"
        role="status"
      >
        Version {{ term.version }} stays published and visible to readers while you work on a draft.
        <template v-if="canPublish">Choose the Published status to publish your changes.</template>
        <template v-else>Your changes are saved as a draft for an authorised publisher.</template>
      </p>

      <div class="glossary-form-grid">
        <!-- Glossary authoring always uses Business Term; kind selection belongs to the Business layer. -->
        <div v-if="collectionContext" class="glossary-form-field">
          <AppSelect
            id="business-term-kind"
            v-model="kind"
            label="Kind"
            :options="kindOptions"
            :disabled="definitionOnly || loading || saving"
            help="Choose a general term, a real-world entity, or a characteristic. Kind changes follow the definition's publication workflow."
          />
        </div>
        <div class="glossary-form-field">
          <AppSelect
            id="business-term-glossary"
            v-model="glossaryId"
            :label="collectionContext ? 'Collection' : 'Glossary'"
            :placeholder="collectionContext ? 'Select a Collection' : 'Select a glossary'"
            :options="glossaryOptions"
            searchable
            :search-placeholder="
              collectionContext ? 'Search Collections...' : 'Search glossaries...'
            "
            required
            :disabled="
              mode === 'edit' ||
              loading ||
              saving ||
              suggesting ||
              !!glossaryError ||
              !glossaries.length
            "
            :helper-text="
              collectionContext
                ? 'The Collection that owns this object or attribute. All eligible Glossaries are available as Collections.'
                : mode === 'edit'
                  ? 'A business term stays in the glossary that owns it.'
                  : glossaries.length
                    ? 'The glossary that this business term belongs to.'
                    : 'Create a glossary before adding business terms.'
            "
            :helper-role="loading ? 'status' : undefined"
            :error="errors.glossary_id || glossaryError"
          />
        </div>

        <div class="glossary-form-field">
          <label for="business-term-name">Name <span aria-hidden="true">*</span></label>
          <input
            id="business-term-name"
            v-model="name"
            class="glossary-form-control"
            maxlength="255"
            autocomplete="off"
            placeholder="e.g. Customer"
            required
            :disabled="definitionOnly || saving || suggesting"
            :aria-invalid="errors.name ? 'true' : undefined"
            :aria-describedby="errors.name ? 'business-term-name-error' : undefined"
          />
          <p
            v-if="errors.name"
            id="business-term-name-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ errors.name }}
          </p>
          <p v-else class="business-term-field-help">
            A clear and concise name for the business term.
          </p>
        </div>

        <div class="glossary-form-field">
          <div class="business-term-parent-picker">
            <AppSelect
              :key="`business-term-parent-${glossaryId ?? 'none'}`"
              id="business-term-parent"
              v-model="parentId"
              :label="collectionContext ? 'Parent concept' : 'Parent business term'"
              placeholder="No parent selected"
              search-placeholder="Search business terms..."
              :options="parentOptions"
              :remote-search="parentSearch"
              searchable
              :disabled="
                definitionOnly ||
                glossaryId === null ||
                loading ||
                saving ||
                suggesting ||
                !!glossaryError
              "
              :helper-text="
                glossaryId === null
                  ? 'Select a glossary before choosing a parent business term.'
                  : 'Optionally place this business term beneath another term in the same glossary.'
              "
            />
            <button
              v-if="parentId !== null"
              id="business-term-parent-clear"
              class="secondary-button business-term-parent-clear"
              type="button"
              :disabled="definitionOnly || saving || suggesting"
              @click="parentId = null"
            >
              Clear parent
            </button>
          </div>
        </div>

        <div class="glossary-form-field glossary-form-field--full">
          <div class="editor-definition-header">
            <label for="business-term-definition"
              >Definition <span aria-hidden="true">*</span></label
            >
            <button
              type="button"
              v-if="agentAvailable"
              class="secondary-button editor-definition-suggest business-term-suggest"
              :disabled="
                loading ||
                saving ||
                suggesting ||
                !name.trim() ||
                !glossaries.some((glossary) => glossary.id === glossaryId)
              "
              :aria-busy="suggesting"
              aria-describedby="business-term-suggestion-status"
              @click="emit('suggestDefinition')"
            >
              <Sparkles class="icon" aria-hidden="true" />
              {{ suggesting ? 'Suggesting...' : 'Suggest with AI' }}
            </button>
          </div>
          <textarea
            id="business-term-definition"
            v-model="definition"
            class="glossary-form-control glossary-form-control--textarea"
            :rows="mode === 'edit' ? 2 : 4"
            required
            placeholder="Provide a clear and concise definition of this business term."
            :disabled="saving || suggesting"
            :aria-invalid="errors.definition ? 'true' : undefined"
            :aria-describedby="errors.definition ? 'business-term-definition-error' : undefined"
          />
          <p
            v-if="errors.definition"
            id="business-term-definition-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ errors.definition }}
          </p>
          <p v-else class="business-term-field-help">
            A detailed description of the business term, including its meaning and usage.
          </p>
          <p v-if="suggestionError" class="glossary-edit-error" role="alert">
            {{ suggestionError }}
          </p>
          <p
            v-if="agentAvailable"
            id="business-term-suggestion-status"
            class="business-term-field-help"
            role="status"
          >
            {{
              suggesting
                ? 'Creating a definition using the term name and data domain context...'
                : suggestionMessage ||
                  'Enter a term name to suggest a definition using its data domain.'
            }}
          </p>
        </div>

        <div class="glossary-form-field">
          <AppSelect
            id="business-term-status"
            v-model="status"
            label="Status"
            :options="statusOptions"
            required
            :disabled="definitionOnly || saving"
            helper-text="The publication status of this business term."
            :error="errors.status"
          />
        </div>

        <div class="glossary-form-field">
          <UserSelect
            id="business-term-owner"
            v-model="ownerId"
            :label="collectionContext ? 'Owner' : 'Business term owner'"
            :options="ownerOptions"
            placeholder="Select an owner"
            search-placeholder="Search people..."
            required
            searchable
            :disabled="definitionOnly || loading || saving || !canEditOwner || !!ownerError"
            helper-text="The person responsible for this business term."
            :error="errors.business_term_owner_id || ownerError"
          />
        </div>
      </div>

      <section class="business-term-properties" aria-labelledby="business-term-properties-title">
        <div class="business-term-properties__header">
          <div>
            <h3 id="business-term-properties-title">Properties</h3>
            <p class="business-term-field-help">
              Custom name and value pairs. They are saved with each revision.
            </p>
          </div>
          <button
            type="button"
            class="secondary-button"
            :disabled="definitionOnly || saving || properties.length >= 100"
            @click="addProperty"
          >
            Add property
          </button>
        </div>
        <ul v-if="properties.length" class="business-term-property-list">
          <li v-for="(property, index) in properties" :key="index" class="business-term-property">
            <input
              v-model="property.name"
              class="glossary-form-control"
              maxlength="255"
              placeholder="Name"
              :aria-label="`Property ${index + 1} name`"
              :disabled="definitionOnly || saving"
            />
            <input
              v-model="property.value"
              class="glossary-form-control"
              placeholder="Value"
              :aria-label="`Property ${index + 1} value`"
              :disabled="definitionOnly || saving"
            />
            <button
              type="button"
              class="secondary-button"
              :aria-label="`Remove property ${index + 1}`"
              :disabled="definitionOnly || saving"
              @click="removeProperty(index)"
            >
              Remove
            </button>
          </li>
        </ul>
        <p v-if="propertyError" class="glossary-edit-error" role="alert">{{ propertyError }}</p>
      </section>

      <div
        v-if="mode === 'edit'"
        class="glossary-form-field glossary-form-field--full business-term-reason"
      >
        <label for="business-term-change-reason">Change summary</label>
        <input
          id="business-term-change-reason"
          v-model="changeReason"
          class="glossary-form-control"
          maxlength="500"
          autocomplete="off"
          placeholder="Optional: why is this changing?"
          :disabled="definitionOnly || saving"
        />
      </div>

      <p v-if="error" class="glossary-edit-error business-term-form-error" role="alert">
        {{ error }}
      </p>
    </section>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.business-term-parent-picker {
  display: grid;
  gap: var(--space-2);
}
.business-term-parent-clear {
  justify-self: start;
  background: var(--bg-surface);
  color: var(--link-color);
}
.business-term-parent-clear:hover:not(:disabled) {
  background: var(--bg-subtle);
  color: var(--link-hover);
}
.business-term-properties {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-5);
}
.business-term-properties h3 {
  margin: 0;
}
.business-term-property-list {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}
.business-term-property {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) auto;
  gap: var(--space-3);
}
.business-term-properties__header {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
}
.business-term-form--compact .business-term-properties__header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
}
.business-term-draft-note {
  margin: 0 0 var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-reason {
  margin-top: var(--space-5);
}
@media (max-width: 700px) {
  .business-term-property {
    grid-template-columns: minmax(0, 1fr);
  }
}
.business-term-form {
  min-width: 0;
}
.business-term-form-card {
  padding: var(--space-5);
}
.business-term-form-card .glossary-edit-card__header {
  margin-bottom: var(--space-4);
}
.business-term-form-card .glossary-form-grid {
  row-gap: var(--space-5);
}
.business-term-form-card .app-select :deep(.app-select__label span),
.business-term-form-card label span {
  color: var(--status-danger);
}
.business-term-field-help {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
/* Shorter gaps and a resizable definition keep the core fields together in edit mode. */
.business-term-form--compact .business-term-form-card {
  padding: var(--space-4);
}
.business-term-form--compact .glossary-form-grid {
  row-gap: var(--space-2);
}
.business-term-form--compact .glossary-form-field,
.business-term-form--compact .glossary-form-field :deep(.app-select) {
  gap: var(--space-1);
}
.business-term-form--compact .glossary-form-control--textarea {
  min-height: var(--form-control-height);
  padding-block: var(--space-2);
}
.business-term-form--compact .business-term-draft-note {
  padding: var(--space-2) var(--space-3);
  background: var(--status-info-bg);
  color: var(--fg-primary);
}
.business-term-form--compact .business-term-properties,
.business-term-form--compact .business-term-reason {
  margin-top: var(--space-3);
}
.business-term-form--compact .business-term-properties {
  gap: var(--space-2);
}
.business-term-form-error {
  margin-top: var(--space-5);
}
@media (max-width: 700px) {
  .business-term-form-card {
    padding: var(--space-4);
  }
  .business-term-form-card .glossary-form-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
