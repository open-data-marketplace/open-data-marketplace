<script setup lang="ts">
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import '../shared/editor-form.css';
import { computed, ref } from 'vue';
import { getBusinessTerm, type BusinessTerm } from '../../services/businessTerms';
import {
  createRelationship,
  describeAssertion,
  updateRelationship,
  type RelationshipType,
  type TermRelationship,
} from '../../services/relationships';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { ArrowRight, Info } from '@lucide/vue';
import TargetTermPicker from './TargetTermPicker.vue';

const props = defineProps<{
  subject: Pick<BusinessTerm, 'id' | 'name' | 'glossary_id' | 'kind'>;
  types: RelationshipType[];
  glossaryNames: Map<number, string>;
  allowAdditionalGlossaries?: boolean | null;
  relationship?: TermRelationship | null;
}>();
const emit = defineEmits<{ saved: [relationship: TermRelationship]; cancel: [] }>();

const typeId = ref<number | null>(props.relationship?.relationship_type_id ?? null);
const isCritical = ref(props.relationship?.is_critical ?? false);
const target = ref<BusinessTerm | null>(null);
const submitting = ref(false);
const error = ref('');
const targetLoading = ref(false);

const editing = computed(() => !!props.relationship);
const lockedEndpoints = computed(
  () => props.relationship?.state === 'published' || !!props.relationship?.replaces_relationship_id,
);
const conceptLabel = (term: { kind?: BusinessTerm['kind'] }) =>
  ENTITY_VISUALS[term.kind ?? 'business_term'].label;
const selectedType = computed(() => props.types.find((type) => type.id === typeId.value) ?? null);
const typeOptions = computed(() =>
  props.types.map((type) => ({
    value: type.id,
    label: type.label,
    description: type.key,
  })),
);
const preview = computed(() =>
  selectedType.value && target.value
    ? describeAssertion(props.subject.name, selectedType.value.label, target.value.name)
    : '',
);
const glossaryName = (id: number) => props.glossaryNames.get(id) ?? 'Another glossary';
const isCrossGlossary = computed(
  () => target.value !== null && target.value.glossary_id !== props.subject.glossary_id,
);

async function loadTarget() {
  if (!props.relationship) return;
  error.value = '';
  targetLoading.value = true;
  try {
    target.value = await getBusinessTerm(props.relationship.object_term_id);
  } catch {
    error.value = 'The current target concept could not be loaded. Retry loading the target.';
  } finally {
    targetLoading.value = false;
  }
}
if (props.relationship) void loadTarget();

async function submit() {
  error.value = '';
  if (typeId.value === null || target.value === null) {
    error.value = 'Choose a relationship type and a target term.';
    return;
  }
  submitting.value = true;
  const data = {
    relationship_type_id: typeId.value,
    object_term_id: target.value.id,
    is_critical: isCritical.value,
  };
  try {
    const saved = props.relationship
      ? await updateRelationship(props.subject.id, props.relationship, data)
      : await createRelationship(props.subject.id, data);
    draftGuard.markSaved();
    emit('saved', saved);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'The relationship could not be saved.';
  } finally {
    submitting.value = false;
  }
}
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({
    type: typeId.value,
    is_critical: isCritical.value,
    target: target.value?.id ?? props.relationship?.object_term_id ?? null,
  }),
  { ready: () => !targetLoading.value, busy: () => submitting.value },
);
</script>

<template>
  <MarketplaceDialog
    :title="editing ? 'Edit relationship' : 'Add relationship'"
    description="The relationship is saved as a draft. Published relationships stay visible until the changes are published."
    widescreen
    :busy="submitting"
    @close="emit('cancel')"
  >
    <form id="relationship-form" class="relationship-form" @submit.prevent="submit">
      <div class="relationship-form__main">
        <div class="glossary-form-grid">
          <div class="glossary-form-field">
            <label for="relationship-subject">Subject</label>
            <div class="relationship-form__concept">
              <EntityIcon :entity-type="subject.kind ?? 'business_term'" size="md" />
              <div>
                <input id="relationship-subject" :value="subject.name" readonly />
                <small>{{ conceptLabel(subject) }}</small>
              </div>
            </div>
          </div>
          <AppSelect
            id="relationship-type"
            v-model="typeId"
            label="Relationship type"
            :options="typeOptions"
            placeholder="Select a relationship type"
            required
            :disabled="lockedEndpoints || submitting"
            :helper-text="
              selectedType?.description ||
              (types.length ? '' : 'No active relationship types are available.')
            "
          />
        </div>
        <p v-if="lockedEndpoints" class="relationship-form__helper">
          Only criticality can be changed here. The published relationship stays visible until this
          draft is published.
        </p>
        <div v-if="lockedEndpoints" class="relationship-form__panel">
          <h3>Target concept</h3>
          <p v-if="targetLoading" role="status">Loading target concept…</p>
          <div v-else-if="target" class="relationship-form__concept">
            <EntityIcon :entity-type="target.kind ?? 'business_term'" size="md" />
            <div>
              <strong>{{ target.name }}</strong
              ><small>{{ conceptLabel(target) }} · {{ glossaryName(target.glossary_id) }}</small>
            </div>
          </div>
          <button v-else class="secondary-button" type="button" @click="loadTarget">
            Retry loading target
          </button>
        </div>
        <TargetTermPicker
          v-else
          id="relationship-target"
          v-model="target"
          :context-glossary-id="subject.glossary_id"
          :context-term-id="subject.id"
          :relationship-type-id="typeId"
          :exclude-term-id="selectedType?.allow_self ? undefined : subject.id"
          :glossary-names="glossaryNames"
          :allow-additional-glossaries="allowAdditionalGlossaries"
          :business-layer="
            subject.kind === 'business_object' || subject.kind === 'business_attribute'
          "
          :disabled="targetLoading || submitting"
        />
      </div>
      <aside class="relationship-form__side">
        <section
          class="relationship-form__panel relationship-preview"
          aria-labelledby="relationship-preview-title"
        >
          <header>
            <h3 id="relationship-preview-title">Relationship preview</h3>
            <MarketplaceStatusBadge label="Draft" tone="warning" />
          </header>
          <p class="relationship-preview__sentence sr-only" aria-live="polite">
            {{
              preview ||
              'Choose a relationship type and a target concept to preview the relationship.'
            }}
          </p>
          <div class="relationship-preview__flow" aria-hidden="true">
            <div class="relationship-form__concept">
              <EntityIcon :entity-type="subject.kind ?? 'business_term'" size="md" />
              <div>
                <strong>{{ subject.name }}</strong
                ><small>{{ conceptLabel(subject) }}</small>
              </div>
            </div>
            <div class="relationship-preview__arrow">
              <span>{{ selectedType?.label || 'Relationship' }}</span
              ><ArrowRight />
            </div>
            <div class="relationship-form__concept">
              <EntityIcon :entity-type="target?.kind ?? 'business_term'" size="md" />
              <div>
                <strong>{{ target?.name || 'Choose a target' }}</strong
                ><small>{{ target ? conceptLabel(target) : 'Target concept' }}</small>
              </div>
            </div>
          </div>
          <p v-if="target" class="relationship-preview__target">
            {{ isCrossGlossary ? `${glossaryName(subject.glossary_id)} → ` : ''
            }}{{ glossaryName(target.glossary_id) }} · {{ target.definition }}
          </p>
        </section>
        <section class="relationship-form__panel">
          <h3>Criticality</h3>
          <fieldset
            class="relationship-criticality"
            :disabled="submitting || targetLoading || (editing && !target)"
          >
            <legend>Critical in this context</legend>
            <div class="relationship-criticality__options">
              <label
                ><input
                  v-model="isCritical"
                  type="radio"
                  name="relationship-criticality"
                  :value="true"
                />
                Yes</label
              >
              <label
                ><input
                  v-model="isCritical"
                  type="radio"
                  name="relationship-criticality"
                  :value="false"
                />
                No</label
              >
            </div>
          </fieldset>
          <div v-if="isCritical" class="relationship-criticality__context">
            <Info aria-hidden="true" />
            <div>
              <strong>Context-specific classification</strong>
              <p>
                This indicates that {{ target?.name || 'the target concept' }} is critical in the
                context of {{ subject.name }}. It does not make either concept globally critical or
                create a CDE designation.
              </p>
            </div>
          </div>
          <p v-else class="relationship-form__helper">
            No means not designated critical in this context, not necessarily assessed as
            non-critical.
          </p>
        </section>
        <section class="relationship-criticality__info">
          <Info aria-hidden="true" />
          <div>
            <h3>About criticality</h3>
            <ul>
              <li>Criticality depends on the relationship, not on the concept itself.</li>
              <li>
                Use this to indicate the importance of the target in the context of the source.
              </li>
              <li>
                Mark a relationship as critical when the target is essential in this context for
                business operations, reporting, compliance or customer experience.
              </li>
              <li>Changes follow the normal draft / publish workflow.</li>
            </ul>
          </div>
        </section>
      </aside>
      <p v-if="error" class="glossary-edit-error" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <button
        class="secondary-button relationship-form__cancel"
        type="button"
        :disabled="submitting"
        @click="draftGuard.run(() => emit('cancel'))"
      >
        Cancel
      </button>
      <button
        class="save-button"
        type="submit"
        form="relationship-form"
        :disabled="
          submitting ||
          targetLoading ||
          typeId === null ||
          !target ||
          (relationship?.state === 'published' && relationship.is_critical === isCritical)
        "
      >
        {{ submitting ? 'Saving…' : editing ? 'Save changes' : 'Create relationship' }}
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.relationship-form {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: var(--space-5);
}
.relationship-form__main,
.relationship-form__side {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-4);
}
.relationship-form__panel {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.relationship-form h3 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.relationship-form__concept {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.relationship-form__concept > div {
  min-width: 0;
}
.relationship-form__concept input {
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-weight: var(--font-weight-semibold);
}
.relationship-form__concept small {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.relationship-preview header {
  display: flex;
  justify-content: space-between;
  gap: var(--space-2);
}
.relationship-preview__flow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  gap: var(--space-2);
  align-items: center;
}
.relationship-preview__arrow {
  display: grid;
  justify-items: center;
  gap: var(--space-1);
  font-size: var(--font-size-badge);
}
.relationship-preview__arrow svg {
  width: var(--icon-size-control);
}
.relationship-preview__target,
.relationship-form__helper {
  margin-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.relationship-criticality {
  margin: 0;
  padding: 0;
  border: 0;
  font-size: var(--font-size-caption);
}
.relationship-criticality legend {
  font-weight: var(--font-weight-semibold);
  margin-bottom: var(--space-3);
}
.relationship-criticality__options {
  display: flex;
  gap: var(--space-5);
}
.relationship-criticality label {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-6);
}
.relationship-criticality__context,
.relationship-criticality__info {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
}
.relationship-criticality__context {
  margin-top: var(--space-3);
  background: var(--status-warning-bg);
  color: var(--fg-primary);
}
.relationship-criticality__info {
  background: var(--status-info-bg);
  color: var(--fg-primary);
}
.relationship-criticality__context > svg,
.relationship-criticality__info > svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.relationship-criticality__context p {
  margin-top: var(--space-1);
}
.relationship-criticality__info ul {
  margin: 0;
  padding-left: var(--space-4);
}
.relationship-form__cancel {
  margin-right: auto;
}
.relationship-form > .glossary-edit-error {
  grid-column: 1 / -1;
}
@media (max-width: 960px) {
  .relationship-form {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 540px) {
  .relationship-preview__flow {
    grid-template-columns: minmax(0, 1fr);
  }
  .relationship-preview__arrow svg {
    transform: rotate(90deg);
  }
}
</style>
