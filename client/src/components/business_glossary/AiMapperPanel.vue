<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, nextTick, ref, watch } from 'vue';
import { Check, LoaderCircle, Sparkles, X } from '@lucide/vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import {
  assetPath,
  metadataText,
  scopeOption,
  searchMappingAssets,
} from '../../services/aiMapping';
import { useAiMapping } from '../../composables/useAiMapping';
import { searchMappingModels } from '../../services/collectionMapping';
import { searchPhysicalMappingAssets } from '../../services/physicalMapping';

const props = defineProps<{
  ownerId: number;
  canManage: boolean;
  canRead?: boolean;
  collectionContext?: boolean;
  physicalContext?: boolean;
}>();
const readAllowed = computed(() => props.canManage || props.canRead === true);
const selectedId = ref<number | null>(null);
const selectedOptions = ref<AppSelectOption<number | null>[]>([]);
const {
  analysis,
  analysisId,
  submitting,
  clearing,
  canClear,
  clear,
  restoring,
  error,
  running,
  blocked,
  updating,
  decisionErrors,
  analyze,
  refresh,
  decide,
} = useAiMapping(props.ownerId, readAllowed, props.collectionContext, props.physicalContext);
const suggestions = computed(() =>
  (analysis.value?.suggestions ?? []).map((row) => ({
    ...row,
    targetContext: 'asset_context' in row ? row.asset_context : row.logical_context,
    sourceContext: 'term_context' in row ? row.term_context : row.logical_context,
    sourceId:
      'business_term_id' in row
        ? row.business_term_id
        : (row.logical_attribute_id ?? row.logical_entity_id),
    sourceHref:
      'business_term_id' in row
        ? `#business-terms/${row.business_term_id}`
        : `#logical-data-models/${props.ownerId}/${row.logical_attribute_id !== null ? 'attributes' : 'entities'}/${row.logical_attribute_id ?? row.logical_entity_id}`,
    targetId:
      'asset_id' in row ? row.asset_id : (row.logical_attribute_id ?? row.logical_entity_id),
  })),
);
const candidateCount = computed(
  () =>
    analysis.value &&
    ('asset_count' in analysis.value ? analysis.value.asset_count : analysis.value.concept_count),
);
const sourceCount = computed(
  () =>
    analysis.value &&
    ('term_count' in analysis.value ? analysis.value.term_count : analysis.value.concept_count),
);
const linkLabel = computed(() =>
  props.physicalContext
    ? 'logical–physical implementation links'
    : props.collectionContext
      ? 'business–logical representation links'
      : 'business term–asset links',
);
const finished = computed(() => !!analysis.value && !running.value);
const scopeName = computed(() => (analysis.value ? scopeOption(analysis.value).label : ''));
const canAnalyze = computed(
  () =>
    contributions.allowed.value &&
    selectedId.value !== null &&
    !submitting.value &&
    !clearing.value &&
    !running.value &&
    !restoring.value &&
    !blocked.value &&
    !updating.value.size,
);
const announcement = ref('');
const clearConfirmation = ref(false);
const clearButton = ref<HTMLButtonElement | null>(null);
watch(analysisId, () => {
  announcement.value = '';
});
watch(
  () => analysis.value?.id,
  () => {
    // Restoration chooses the persisted run's scope once; later picker changes never relabel results.
    if (!analysis.value) {
      selectedId.value = null;
      selectedOptions.value = [];
      return;
    }
    const option = scopeOption(analysis.value);
    selectedOptions.value = [option];
    selectedId.value = option.value;
  },
);
async function review(id: number, decision: 'accept' | 'decline') {
  if (decision === 'accept' && !(await contributions.check())) return;
  // Announce authoritative outcomes while retaining every row and its original position.
  await decide(id, decision);
  const row = suggestions.value.find((item) => item.id === id);
  if (row && !decisionErrors.value[id])
    announcement.value = `${metadataText(row.sourceContext, 'name')} mapping ${row.status}.`;
}
async function confirmClear(confirmed: boolean) {
  // Confirmation explains permanent review deletion while preserving accepted links.
  clearConfirmation.value = false;
  if (!confirmed) {
    clearButton.value?.focus();
    return;
  }
  if (!(await contributions.check())) return;
  const removed = await clear();
  await nextTick();
  if (removed) {
    announcement.value = `Analysis cleared. Accepted ${linkLabel.value} have been kept.`;
    document.getElementById('ai-mapper-asset')?.focus();
  } else clearButton.value?.focus();
}
// Proposal history and safe-stop declines retain ordinary authority while new analysis and acceptance require contributions.
const contributions = useContributionAccess(
  () => (props.physicalContext ? 'logical_data_model' : 'glossary'),
  () => ({ resourceId: props.ownerId }),
  'edit',
  () => readAllowed.value,
);
async function startAnalysis() {
  if (selectedId.value === null || !(await contributions.check())) return;
  await analyze(selectedId.value);
}
</script>

<template>
  <section class="ai-mapper" aria-labelledby="ai-mapper-title">
    <header class="ai-mapper__header">
      <span class="ai-mapper__symbol" aria-hidden="true"><Sparkles /></span>
      <div>
        <h2 id="ai-mapper-title">
          {{
            physicalContext
              ? 'Map logical concepts to physical data assets'
              : collectionContext
                ? 'Map business concepts to a logical data model'
                : 'Map business terms to data assets'
          }}
        </h2>
        <p v-if="physicalContext">
          Use model definitions and domain context to propose Entity–Table and Attribute–Column
          implementations. Only logical concepts without an implementation are proposed.
        </p>
        <p v-else-if="collectionContext">
          Use Collection and domain context to propose Object–Entity and Attribute–Attribute
          representations. Only unmapped concepts are proposed.
        </p>
        <p v-else>Analyze this glossary against a database or table in its data domain.</p>
      </div>
    </header>
    <p v-if="blocked" role="alert">
      You do not have permission to analyze or review mappings in this
      {{ physicalContext ? 'Logical Data Model' : collectionContext ? 'Collection' : 'glossary' }}.
      Your access may have changed.
    </p>
    <ContributionNotice :message="contributions.message.value" />
    <form class="ai-mapper__setup" @submit.prevent="startAnalysis">
      <AppSelect
        id="ai-mapper-asset"
        v-model="selectedId"
        :label="collectionContext ? 'Select logical data model' : 'Select asset database or table'"
        :options="selectedOptions"
        :remote-search="
          (query, signal) =>
            (physicalContext
              ? searchPhysicalMappingAssets
              : collectionContext
                ? searchMappingModels
                : searchMappingAssets)(ownerId, query, signal)
        "
        searchable
        show-selected-badge
        :placeholder="
          collectionContext ? 'Search logical data models…' : 'Search databases or tables…'
        "
        :search-placeholder="collectionContext ? 'Search models…' : 'Search assets…'"
        :empty-text="
          collectionContext
            ? 'No matching published logical data models.'
            : 'No matching databases or tables.'
        "
        :disabled="blocked || submitting || running || clearing || restoring"
      />
      <div class="ai-mapper__actions">
        <button
          type="submit"
          v-if="contributions.allowed.value || (contributions.loading.value && canManage)"
          class="button button-primary ai-mapper__analyze"
          :disabled="!canAnalyze"
        >
          <LoaderCircle
            v-if="submitting || running"
            class="ai-mapper__spinner"
            aria-hidden="true"
          />
          <Sparkles v-else aria-hidden="true" />
          {{
            analysis?.status === 'queued'
              ? 'Queued…'
              : submitting || running
                ? 'Analyzing…'
                : 'Analyze'
          }}
        </button>
        <button
          v-if="analysisId !== null && contributions.allowed.value"
          ref="clearButton"
          type="button"
          class="button button-secondary"
          :disabled="!canClear || !contributions.allowed.value"
          @click="clearConfirmation = true"
        >
          {{ clearing ? 'Clearing…' : 'Clear analysis' }}
        </button>
      </div>
    </form>
    <p v-if="analysis?.status === 'queued'" class="ai-mapper__notice" role="status">
      Waiting for the analysis worker. You can clear this analysis and try again. If it stays
      queued, ask an administrator to check that the AI mapping worker is running.
    </p>
    <p v-else-if="submitting || running" class="ai-mapper__notice" role="status">
      {{
        physicalContext
          ? 'Analyzing logical model and selected assets…'
          : collectionContext
            ? 'Analyzing Collection and selected logical model…'
            : 'Analyzing glossary and selected assets…'
      }}
      <template v-if="analysis && analysis.total_batches > 0">
        {{ analysis.completed_batches }} of {{ analysis.total_batches }} batches processed<span
          v-if="analysis.failed_batches"
        >
          · {{ analysis.failed_batches }} batches with errors</span
        >.
      </template>
    </p>
    <p v-else-if="restoring" class="ai-mapper__notice" role="status">Loading saved analysis…</p>
    <div v-if="error" class="ai-mapper__error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="analysisId && !blocked"
        type="button"
        class="button button-secondary"
        :disabled="restoring || clearing"
        @click="refresh"
      >
        Retry loading analysis
      </button>
    </div>
    <div v-if="analysis" class="ai-mapper__scope">
      Results scope: <strong>{{ scopeName }}</strong>
      <span v-if="metadataText(analysis.scope_context, 'qualified_name')">
        · {{ metadataText(analysis.scope_context, 'qualified_name') }}</span
      >
      <span v-if="analysis.status !== 'queued'">
        · {{ sourceCount }}
        {{
          physicalContext
            ? 'logical concepts'
            : collectionContext
              ? 'business concepts'
              : 'business terms'
        }}
        · {{ candidateCount }} candidate
        {{ collectionContext ? 'logical concepts' : 'assets' }}</span
      >
    </div>
    <section v-if="finished" class="ai-mapper__results" aria-labelledby="ai-mapper-results-title">
      <h3 id="ai-mapper-results-title">Proposed mappings</h3>
      <p
        v-if="['queue_timeout', 'execution_timeout'].includes(analysis?.failure_code ?? '')"
        class="ai-mapper__warning"
        role="status"
      >
        {{
          analysis?.failure_code === 'queue_timeout'
            ? 'Analysis timed out waiting for a worker (1-minute limit).'
            : 'Analysis timed out (20-second execution limit).'
        }}
        Saved proposals and review decisions are preserved. Select the scope and Analyze again to
        start a new run.
      </p>
      <p v-else-if="analysis?.status === 'incomplete'" class="ai-mapper__warning" role="status">
        Analysis incomplete: some scope was not analyzed. Review the available proposals or select
        the scope and Analyze again to start a separate run.
      </p>
      <p v-else-if="analysis?.status === 'failed'" class="ai-mapper__error" role="alert">
        Analysis failed. Select the scope and use Analyze to retry in a new run. Existing review
        decisions are preserved.
      </p>
      <p v-if="suggestions.length" class="ai-mapper__summary">
        {{ suggestions.length }} suggestions · Review each mapping before creating a link
      </p>
      <p v-else-if="analysis?.status === 'completed'" class="ai-mapper__summary" role="status">
        No mappings were proposed for this scope. You can select another
        {{ collectionContext ? 'logical model' : 'database or table' }} and analyze again.
      </p>
      <p v-else class="ai-mapper__summary">No proposals are available from this analysis.</p>
      <MarketplaceTableSurface v-if="suggestions.length" label="Proposed mappings" compact>
        <colgroup>
          <col class="ai-mapper__asset-col" />
          <col class="ai-mapper__term-col" />
          <col class="ai-mapper__reason-col" />
          <col class="ai-mapper__decision-col" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">{{ collectionContext ? 'Logical concept' : 'Data asset' }}</th>
            <th scope="col">
              {{
                physicalContext
                  ? 'Logical concept'
                  : collectionContext
                    ? 'Business concept'
                    : 'Proposed business term'
              }}
            </th>
            <th scope="col">Reason for suggestion</th>
            <th scope="col">Decision</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in suggestions" :key="row.id" :data-suggestion-id="row.id">
            <td>
              <div class="ai-mapper__asset">
                <EntityIcon
                  :entity-type="
                    collectionContext
                      ? metadataText(row.targetContext, 'kind') === 'logical_attribute'
                        ? 'logical_attribute'
                        : 'logical_entity'
                      : 'data_asset'
                  "
                  :asset-type="metadataText(row.targetContext, 'type')"
                  variant="soft"
                  size="sm"
                />
                <div>
                  <strong>{{
                    metadataText(row.targetContext, 'name') || `Concept ${row.targetId}`
                  }}</strong>
                  <span v-if="collectionContext"
                    >{{
                      metadataText(row.targetContext, 'kind') === 'logical_attribute'
                        ? 'Logical attribute'
                        : 'Logical entity'
                    }}
                    · {{ metadataText(row.targetContext, 'model_name') }}</span
                  >
                  <span
                    v-if="
                      collectionContext &&
                      row.targetContext.parent &&
                      typeof row.targetContext.parent === 'object' &&
                      'name' in row.targetContext.parent
                    "
                    >{{ row.targetContext.parent.name }}</span
                  >
                  <span v-if="!collectionContext">{{
                    assetPath(row.targetContext) || `Asset #${row.targetId}`
                  }}</span>
                </div>
              </div>
            </td>
            <td>
              <a :href="row.sourceHref" :title="metadataText(row.sourceContext, 'definition')">{{
                metadataText(row.sourceContext, 'name') || `Concept ${row.sourceId}`
              }}</a>
              <span v-if="physicalContext" class="ai-mapper__source-meta">
                {{
                  metadataText(row.sourceContext, 'kind') === 'logical_attribute'
                    ? 'Logical attribute'
                    : 'Logical entity'
                }}
                <template
                  v-if="
                    row.sourceContext.parent &&
                    typeof row.sourceContext.parent === 'object' &&
                    'name' in row.sourceContext.parent
                  "
                >
                  · {{ row.sourceContext.parent.name }}
                </template>
              </span>
            </td>
            <td class="ai-mapper__reason">{{ row.reason }}</td>
            <td>
              <div
                v-if="row.status === 'pending'"
                class="ai-mapper__decisions"
                :aria-busy="updating.has(row.id)"
              >
                <button
                  type="button"
                  class="button button-secondary ai-mapper__accept"
                  :disabled="blocked || updating.has(row.id) || submitting || clearing"
                  v-if="contributions.allowed.value"
                  :aria-label="`Accept mapping for ${metadataText(row.targetContext, 'name')} to ${metadataText(row.sourceContext, 'name')}`"
                  @click="review(row.id, 'accept')"
                >
                  <LoaderCircle
                    v-if="updating.has(row.id)"
                    class="ai-mapper__spinner"
                    aria-hidden="true"
                  /><Check v-else aria-hidden="true" />{{
                    updating.has(row.id) ? 'Saving…' : 'Accept'
                  }}
                </button>
                <button
                  type="button"
                  class="button button-secondary"
                  :disabled="blocked || updating.has(row.id) || submitting || clearing"
                  :aria-label="`Decline mapping for ${metadataText(row.targetContext, 'name')} to ${metadataText(row.sourceContext, 'name')}`"
                  @click="review(row.id, 'decline')"
                >
                  <X aria-hidden="true" />Decline
                </button>
              </div>
              <MarketplaceStatusBadge
                v-else
                :label="row.status === 'accepted' ? 'Accepted' : 'Declined'"
                :tone="row.status === 'accepted' ? 'success' : 'neutral'"
              />
              <p v-if="decisionErrors[row.id]" class="ai-mapper__row-error" role="alert">
                {{ decisionErrors[row.id] }} Try the decision again when available.
              </p>
            </td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <p v-if="suggestions.length" class="ai-mapper__footnote">
        {{
          physicalContext
            ? 'Accepting creates a canonical physical implementation. Entities map only to Tables; Attributes map only to Columns. Business links and existing implementations are not replaced.'
            : collectionContext
              ? 'Accepting creates a canonical logical representation. Objects map only to Entities; Attributes map only to Attributes. Existing representations are not replaced.'
              : 'Accepting a suggestion creates a business term–asset link.'
        }}
      </p>
    </section>
    <MarketplaceConfirmationDialog
      :open="clearConfirmation"
      title="Clear this analysis?"
      :message="`This stops any queued or running analysis and permanently deletes its proposals and review decisions. An in-flight AI request may finish, but its results will be discarded. Accepted ${linkLabel} and audit history will be kept. This cannot be undone.`"
      confirm-label="Clear analysis"
      danger
      @decide="confirmClear"
    />
    <p v-if="clearing" class="ai-mapper__notice" role="status">Clearing saved analysis…</p>
    <p class="sr-only" role="status" aria-live="polite">{{ announcement }}</p>
  </section>
</template>

<style scoped>
.ai-mapper {
  /* One full-width review surface keeps selection and independent decisions together. */
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.ai-mapper__header {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}
.ai-mapper h2,
.ai-mapper h3,
.ai-mapper p {
  margin: 0;
}
.ai-mapper h2 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-section-heading);
}
.ai-mapper h3 {
  font-size: var(--font-size-card-title);
}
.ai-mapper__header p,
.ai-mapper__summary,
.ai-mapper__footnote,
.ai-mapper__scope {
  color: var(--fg-secondary);
}
.ai-mapper__symbol {
  display: flex;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-card);
  color: var(--entity-glossary-color);
  background: var(--entity-glossary-background);
}
.ai-mapper__symbol svg {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.ai-mapper__setup {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  max-width: 980px;
  align-items: end;
  gap: var(--space-5);
}
.ai-mapper__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.ai-mapper__analyze {
  justify-self: start;
}
.ai-mapper__scope,
.ai-mapper__notice {
  margin-top: var(--space-2);
  font-size: var(--font-size-caption);
}
.ai-mapper__results {
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.ai-mapper .ai-mapper__summary {
  margin-block: var(--space-1) var(--space-4);
  font-size: var(--font-size-caption);
}
.ai-mapper__asset {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.ai-mapper__asset > div {
  min-width: 0;
}
.ai-mapper__asset strong,
.ai-mapper__asset span,
.ai-mapper__source-meta {
  display: block;
  overflow-wrap: anywhere;
}
.ai-mapper__asset strong {
  color: var(--fg-primary);
}
.ai-mapper__asset span,
.ai-mapper__source-meta {
  margin-top: 0;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.ai-mapper__reason {
  overflow-wrap: anywhere;
  color: var(--fg-secondary);
  line-height: var(--line-height-body);
}
.ai-mapper__decisions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.ai-mapper__decisions .button {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.ai-mapper .ai-mapper__decisions .button.ai-mapper__accept {
  border-color: var(--action-bg);
  color: var(--link-color);
}
.ai-mapper .ai-mapper__decisions .button.ai-mapper__accept:hover:not(:disabled) {
  background: var(--action-bg);
  color: var(--action-text);
}
.ai-mapper__asset-col {
  width: 28%;
}
.ai-mapper__term-col {
  width: 20%;
}
.ai-mapper__reason-col {
  width: 32%;
}
.ai-mapper__decision-col {
  width: 20%;
}
.ai-mapper .ai-mapper__footnote {
  margin-top: var(--space-3);
  font-size: var(--font-size-caption);
}
.ai-mapper__error,
.ai-mapper .ai-mapper__row-error {
  color: var(--status-danger);
}
.ai-mapper__error {
  margin-block: var(--space-3);
}
.ai-mapper .ai-mapper__row-error {
  margin-top: var(--space-2);
  font-size: var(--font-size-caption);
}
.ai-mapper .ai-mapper__warning {
  margin-block: var(--space-3);
  color: var(--status-warning);
}
.ai-mapper__spinner {
  animation: ai-mapper-spin 1s linear infinite;
}
/* Compact wrapping rows match the reference while the shared surface owns horizontal scrolling. */
.ai-mapper :deep(.marketplace-table) {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.ai-mapper :deep(.marketplace-table th) {
  height: var(--space-7);
}
.ai-mapper :deep(.marketplace-table td) {
  padding-block: var(--space-1);
}
.ai-mapper :deep(.app-select__trigger),
.ai-mapper :deep(.app-select__trigger:hover:not(:disabled)) {
  background: var(--bg-surface);
  color: var(--fg-primary);
}
@keyframes ai-mapper-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .ai-mapper__spinner {
    animation: none;
  }
}
@media (max-width: 720px) {
  .ai-mapper {
    padding: var(--space-4);
  }
  .ai-mapper__header {
    align-items: flex-start;
  }
  .ai-mapper__setup {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
  }
}
</style>
