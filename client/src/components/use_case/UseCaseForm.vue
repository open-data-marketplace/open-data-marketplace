<script setup lang="ts">
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import UserSelect from '../shared/UserSelect.vue';
import { Sparkles } from '@lucide/vue';
import UseCaseContextDialog from './UseCaseContextDialog.vue';
import type { UseCaseContextDraft } from '../../services/generated/use_case_context_draft';
import type { IssueContextDraft } from '../../services/generated/issue_context_draft';
import { computed, nextTick, ref } from 'vue';
import UseCaseStrategyFields from './UseCaseStrategyFields.vue';
import type { UserIdentity } from '../../services/auth';
import type { Domain } from '../../services/domains';
import type { UseCaseStatus, UseCaseType, UseCaseWrite } from '../../services/useCases';
import { useCaseStatusLabels, useCaseTypeLabels } from '../../services/useCases';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const agentAvailable = useAgentAvailability();

const props = defineProps<{
  mode: 'create' | 'edit';
  saving: boolean;
  submissionDisabled?: boolean;
  domains: Domain[];
  users: UserIdentity[];
  canEditOwner: boolean;
  error?: string;
}>();
const form = defineModel<UseCaseWrite>({ required: true });
const emit = defineEmits<{ submit: []; cancel: [] }>();
const submitted = ref(false);
// Context generation belongs to the unsaved form and can suggest narrative and strategic fields for author review.
const contextOpen = ref(false);
const contextNotice = ref('');
const contextTrigger = ref<HTMLButtonElement | null>(null);
const replacesText = computed(
  () => !!(form.value.name || form.value.description || form.value.business_objective),
);
async function closeContext(draft: UseCaseContextDraft | IssueContextDraft | null) {
  // Preserve an existing manual strategic assessment while filling an otherwise unassessed draft.
  contextOpen.value = false;
  if (draft && 'name' in draft) {
    const hasStrategy = !!(
      form.value.strategic_importance ||
      form.value.strategic_drivers?.length ||
      form.value.strategic_justification?.trim()
    );
    form.value = {
      ...form.value,
      name: draft.name,
      description: draft.description,
      business_objective: draft.business_objective,
      ...(!hasStrategy
        ? {
            strategic_importance: draft.strategic_importance ?? null,
            strategic_drivers: [...(draft.strategic_drivers ?? [])],
            strategic_justification: draft.strategic_justification ?? null,
          }
        : {}),
    };
    contextNotice.value = hasStrategy
      ? 'Text fields pre-filled. Your existing strategic selections were preserved. Review before saving.'
      : 'Text fields and supported strategic suggestions pre-filled. Review before saving.';
  }
  await nextTick();
  if (draft && 'name' in draft) document.getElementById('use-case-name')?.focus();
  else contextTrigger.value?.focus();
}

const errors = computed(() => ({
  name: submitted.value && !form.value.name.trim() ? 'Enter a use case name.' : '',
  description: submitted.value && !form.value.description.trim() ? 'Enter a description.' : '',
  business_objective:
    submitted.value && !form.value.business_objective.trim() ? 'Enter a business objective.' : '',
  strategic_justification:
    submitted.value &&
    ['critical', 'high'].includes(form.value.strategic_importance ?? '') &&
    !form.value.strategic_justification?.trim()
      ? 'Explain why this use case has High or Critical strategic importance.'
      : '',
  domain_id: submitted.value && !form.value.domain_id ? 'Select a data domain.' : '',
}));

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
  })),
);
const statusOptions: AppSelectOption<UseCaseStatus>[] = (
  Object.keys(useCaseStatusLabels) as UseCaseStatus[]
).map((value) => ({ value, label: useCaseStatusLabels[value] }));
const typeOptions: AppSelectOption<UseCaseType>[] = (
  Object.keys(useCaseTypeLabels) as UseCaseType[]
).map((value) => ({ value, label: useCaseTypeLabels[value] }));

function submit() {
  submitted.value = true;
  if (!Object.values(errors.value).some(Boolean)) emit('submit');
}
</script>

<template>
  <form class="glossary-edit-card" novalidate :aria-busy="saving" @submit.prevent="submit">
    <header class="glossary-edit-card__header use-case-form-header">
      <div>
        <h2>Use case details</h2>
        <p>
          {{
            mode === 'create'
              ? 'Add the core information for this use case.'
              : 'Manage the core information of this use case.'
          }}
        </p>
      </div>
      <button
        v-if="mode === 'create' && agentAvailable"
        ref="contextTrigger"
        type="button"
        class="button button-secondary use-case-context-trigger"
        :disabled="saving"
        @click="contextOpen = true"
      >
        <Sparkles aria-hidden="true" /> Generate from context
      </button>
    </header>
    <p v-if="contextNotice" class="use-case-context-notice" role="status">{{ contextNotice }}</p>
    <UseCaseContextDialog
      v-if="mode === 'create' && agentAvailable"
      :open="contextOpen"
      :replaces-text="replacesText"
      :domain-id="form.domain_id || null"
      @close="closeContext"
    />

    <div class="glossary-form-grid">
      <div class="glossary-form-field glossary-form-field--full">
        <label for="use-case-name">Use case name <span aria-hidden="true">*</span></label>
        <input
          id="use-case-name"
          v-model="form.name"
          class="glossary-form-control"
          maxlength="255"
          autocomplete="off"
          placeholder="e.g. Claims fraud detection"
          required
          :disabled="saving"
          :aria-invalid="errors.name ? 'true' : undefined"
          :aria-describedby="errors.name ? 'use-case-name-error' : undefined"
        />
        <p v-if="errors.name" id="use-case-name-error" class="glossary-edit-error" role="alert">
          {{ errors.name }}
        </p>
      </div>

      <div class="glossary-form-field glossary-form-field--full">
        <label for="use-case-description">Description <span aria-hidden="true">*</span></label>
        <textarea
          id="use-case-description"
          v-model="form.description"
          class="glossary-form-control glossary-form-control--textarea"
          rows="5"
          :placeholder="
            mode === 'create'
              ? 'Describe the business challenge, how data is used and the value this use case creates...'
              : undefined
          "
          required
          :disabled="saving"
          :aria-invalid="errors.description ? 'true' : undefined"
          :aria-describedby="errors.description ? 'use-case-description-error' : undefined"
        />
        <p
          v-if="errors.description"
          id="use-case-description-error"
          class="glossary-edit-error"
          role="alert"
        >
          {{ errors.description }}
        </p>
      </div>

      <div class="glossary-form-field glossary-form-field--full">
        <label for="use-case-business-objective"
          >Business objective <span aria-hidden="true">*</span></label
        >
        <textarea
          id="use-case-business-objective"
          v-model="form.business_objective"
          class="glossary-form-control glossary-form-control--textarea"
          rows="3"
          placeholder="The problem or opportunity this use case addresses..."
          required
          :disabled="saving"
          :aria-invalid="errors.business_objective ? 'true' : undefined"
          :aria-describedby="
            errors.business_objective ? 'use-case-business-objective-error' : undefined
          "
        />
        <p
          v-if="errors.business_objective"
          id="use-case-business-objective-error"
          class="glossary-edit-error"
          role="alert"
        >
          {{ errors.business_objective }}
        </p>
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="use-case-domain"
          v-model="form.domain_id"
          label="Data domain"
          placeholder="Select a domain"
          :options="domainOptions"
          required
          :disabled="saving || !domains.length"
        />
        <p v-if="errors.domain_id" class="glossary-edit-error" role="alert">
          {{ errors.domain_id }}
        </p>
      </div>

      <div class="glossary-form-field">
        <UserSelect
          id="use-case-owner"
          v-model="form.use_case_owner_id"
          label="Owner"
          placeholder="Select an owner"
          :options="ownerOptions"
          required
          :disabled="saving || !canEditOwner"
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="use-case-type"
          v-model="form.type"
          label="Type"
          :options="typeOptions"
          required
          :disabled="saving"
        />
      </div>

      <div class="glossary-form-field">
        <AppSelect
          id="use-case-status"
          v-model="form.status"
          label="Status"
          :options="statusOptions"
          :disabled="saving"
        />
      </div>
    </div>

    <UseCaseStrategyFields
      v-model="form"
      :saving="saving"
      :error="errors.strategic_justification"
    />

    <p v-if="error" class="glossary-edit-error" role="alert">
      {{ error }}
    </p>

    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button class="save-button" type="submit" :disabled="saving || submissionDisabled">
        {{
          saving
            ? mode === 'create'
              ? 'Creating...'
              : 'Saving...'
            : mode === 'create'
              ? 'Create use case'
              : 'Save changes'
        }}
        <MarketplaceIcon v-if="!saving" name="arrow" />
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>

<style scoped>
.use-case-form-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.use-case-context-trigger svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.use-case-context-trigger {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-small);
  white-space: nowrap;
}
.use-case-context-notice {
  margin: 0 0 var(--space-4);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  color: var(--status-success);
  font-size: var(--font-size-small);
}
</style>
