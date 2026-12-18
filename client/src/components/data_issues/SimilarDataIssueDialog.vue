<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue';
import { Info, Search, Sparkles } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import type { IssueDetail } from '../../services/generated/issue_detail';
import {
  findSimilarDataIssues,
  searchDataIssueCandidates,
  similarIssueCandidate,
  type IssueCandidate,
} from '../../services/dataIssueFinder';

const props = defineProps<{ issue: Pick<IssueDetail, 'id' | 'reference' | 'title'> }>();
const emit = defineEmits<{ close: []; selected: [issue: IssueCandidate] }>();
const id = useId();
const query = ref('');
const includeClosed = ref(true);
const mode = ref<'keyword' | 'ai'>('keyword');
const appliedQuery = ref('');
const results = ref<IssueCandidate[]>([]);
const selectedId = ref<number | null>(null);
const busy = ref(false);
const error = ref('');
const searched = ref(false);
const checked = ref(0);
const total = ref(0);
const nextOffset = ref<number | null>(null);
const warnings = ref<string[]>([]);
let controller: AbortController | undefined;
let generation = 0;
const selected = computed(() => results.value.find((item) => item.id === selectedId.value));
const resultTitle = computed(() =>
  mode.value === 'ai'
    ? `${results.value.length} similar issue${results.value.length === 1 ? '' : 's'}`
    : `${results.value.length} search result${results.value.length === 1 ? '' : 's'}`,
);
function statusLabel(status: string): string {
  // Use the same business-readable lifecycle names as the issue detail page.
  return status.charAt(0) + status.slice(1).toLowerCase().replace(/_/g, ' ');
}
async function search(kind: 'keyword' | 'ai', more = false, repeat = false): Promise<void> {
  // Only the latest search may publish results; closing or replacing a search cancels its reads.
  controller?.abort();
  controller = new AbortController();
  const current = ++generation;
  const signal = controller.signal;
  if (!repeat && !more) appliedQuery.value = query.value.trim();
  mode.value = kind;
  busy.value = true;
  error.value = '';
  selectedId.value = null;
  warnings.value = [];
  if (!more) results.value = [];
  try {
    if (kind === 'ai') {
      // Similarity remains advisory and respects the tool's existing issue visibility policy.
      const page = await findSimilarDataIssues(
        {
          issue_id: props.issue.id,
          ...(appliedQuery.value ? { description: appliedQuery.value } : {}),
          category: 'QUALITY',
          include_closed: includeClosed.value,
          limit: 5,
        },
        signal,
      );
      if (current !== generation) return;
      results.value = page.items
        .filter((item) => item.id !== props.issue.id)
        .map(similarIssueCandidate);
      warnings.value = [...(page.warnings ?? [])];
      if (page.truncated)
        warnings.value.push(
          'Additional matches may exist. Refine your description or use keyword search.',
        );
      nextOffset.value = null;
    } else {
      const page = await searchDataIssueCandidates(
        props.issue.id,
        appliedQuery.value,
        includeClosed.value,
        more ? (nextOffset.value ?? 0) : 0,
        signal,
      );
      if (current !== generation) return;
      results.value = more ? [...results.value, ...page.items] : page.items;
      checked.value = page.checked;
      total.value = page.total;
      nextOffset.value = page.nextOffset;
    }
    searched.value = true;
  } catch (cause) {
    if (current !== generation || signal.aborted) return;
    error.value =
      cause instanceof Error ? cause.message : 'Issues could not be loaded. Please try again.';
  } finally {
    if (current === generation) busy.value = false;
  }
}
function choose(): void {
  // Hand the reviewed reference to the closure form; selecting never closes the issue.
  if (selected.value && !busy.value && !error.value) emit('selected', selected.value);
}
onMounted(() => {
  void search('keyword');
});
onBeforeUnmount(() => {
  // Discard late results when the user returns to the closure review.
  generation++;
  controller?.abort();
});
</script>

<template>
  <MarketplaceDialog
    class="similar-issue-dialog subtle-control-focus"
    title="Find an existing data quality issue"
    description="Review a match and select the issue this report duplicates."
    entity-type="data_issue"
    wide
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="similar-issue-heading">
        <EntityIcon entity-type="data_issue" size="lg" variant="soft" />
        <div>
          <h2 :id="titleId">Find an existing data quality issue</h2>
          <p :id="`${titleId}-description`">
            Review a match and select the issue this report duplicates.
          </p>
        </div>
      </div>
    </template>
    <form class="similar-issue-search" @submit.prevent="search('keyword')">
      <label class="tag-field" :for="`${id}-query`">Search by name or description</label>
      <div class="similar-issue-search__controls">
        <input
          :id="`${id}-query`"
          v-model="query"
          type="search"
          maxlength="2000"
          placeholder="Enter an issue name or describe the problem…"
          autocomplete="off"
        />
        <button class="tag-button" type="submit" :disabled="busy">
          <Search aria-hidden="true" /> Search
        </button>
      </div>
    </form>
    <section class="similar-issue-ai" aria-label="AI similarity search">
      <div>
        <strong>Find a match with AI</strong>
        <p>Use this issue’s details to find related problems, even when the wording differs.</p>
        <span>Current issue: {{ issue.reference }} · {{ issue.title }}</span>
      </div>
      <button
        class="tag-button similar-issue-ai__button"
        type="button"
        :disabled="busy"
        @click="search('ai')"
      >
        <Sparkles aria-hidden="true" /> Find similar with AI
      </button>
    </section>
    <div class="similar-issue-results-heading">
      <h3 :id="`${id}-results`">{{ searched ? resultTitle : 'Find an issue' }}</h3>
      <label class="tag-check"
        ><input v-model="includeClosed" type="checkbox" @change="search(mode, false, true)" />
        Include closed issues</label
      >
    </div>
    <p class="similar-issue-caption" role="status" aria-live="polite">
      <template v-if="busy">{{
        mode === 'ai' ? 'Finding similar issues…' : 'Searching issue names and descriptions…'
      }}</template>
      <template v-else-if="searched && !error">{{
        mode === 'ai'
          ? 'Based on the current issue · Most similar first'
          : `Checked ${checked} of ${total} issues · Newest first`
      }}</template>
    </p>
    <div v-if="error" class="tag-error" role="alert">
      {{ error }}
      <button class="tag-button" type="button" :disabled="busy" @click="search(mode, false, true)">
        Try again
      </button>
    </div>
    <p v-for="warning in warnings" :key="warning" class="tag-notice">{{ warning }}</p>
    <fieldset
      v-if="results.length"
      class="similar-issue-results"
      :aria-labelledby="`${id}-results`"
      :disabled="busy"
      :aria-busy="busy"
    >
      <label v-for="item in results" :key="item.id" class="similar-issue-result">
        <input
          v-model="selectedId"
          type="radio"
          :name="`${id}-selection`"
          :value="item.id"
          :aria-label="`${item.reference}: ${item.title}`"
        />
        <span class="similar-issue-result__content">
          <span class="similar-issue-result__heading"
            ><span>{{ item.reference }}</span
            ><span class="similar-issue-result__badges"
              ><span class="similar-issue-badge">{{ statusLabel(item.status) }}</span
              ><span
                v-if="item.similarity"
                class="similar-issue-badge similar-issue-badge--match"
                >{{ item.similarity.similarity_label }}</span
              ></span
            ></span
          >
          <strong class="similar-issue-result__title">{{ item.title }}</strong>
          <span class="similar-issue-result__description">{{ item.description }}</span>
          <span class="similar-issue-result__metadata"
            >{{ item.data_domain.name
            }}<template v-if="item.subjectName"> · {{ item.subjectName }}</template></span
          >
          <span
            v-if="item.similarity?.match_reasons.length"
            class="similar-issue-result__reasons"
            >{{ item.similarity.match_reasons.map((reason) => reason.text).join(' · ') }}</span
          >
          <span
            v-if="item.status === 'CLOSED' && item.resolution_summary"
            class="similar-issue-result__resolution"
            ><strong>Resolution:</strong> {{ item.resolution_summary }}</span
          >
        </span>
      </label>
    </fieldset>
    <p v-else-if="searched && !busy && !error" class="tag-message">
      {{
        nextOffset !== null
          ? 'No matches in the issues checked so far. Search more issues or try AI suggestions.'
          : 'No matching issues found. Try different words or find similar issues with AI.'
      }}
    </p>
    <button
      v-if="mode === 'keyword' && nextOffset !== null"
      type="button"
      class="tag-button similar-issue-more"
      :disabled="busy"
      @click="search('keyword', true)"
    >
      Search more issues
    </button>
    <p class="similar-issue-caution">
      <Info aria-hidden="true" /> Similarity is a suggestion. Review the issue before marking this
      report as a duplicate.
    </p>
    <template #footer>
      <span class="similar-issue-selection">{{
        selected ? `Selected: ${selected.reference}` : 'No issue selected'
      }}</span>
      <div class="similar-issue-footer-actions">
        <button class="tag-button" type="button" @click="emit('close')">Cancel</button
        ><button
          class="tag-button tag-button--primary"
          type="button"
          :disabled="!selected || busy || !!error"
          @click="choose"
        >
          Use selected issue
        </button>
      </div>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
/* Keep the issue identity beside the title, with the description aligned beneath it. */
.similar-issue-heading {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}
.similar-issue-heading :deep(.entity-icon) {
  flex-shrink: 0;
}
/* Shared dialog chrome stays familiar while the results scroll between a fixed heading and footer. */
.similar-issue-dialog {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.similar-issue-dialog :deep(.tag-dialog__heading),
.similar-issue-dialog :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.similar-issue-dialog :deep(.tag-dialog__heading) {
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.similar-issue-dialog :deep(.tag-dialog__body) {
  padding-top: var(--space-5);
  gap: var(--space-3);
}
.similar-issue-dialog :deep(.tag-dialog__heading p) {
  color: var(--fg-secondary);
}
.similar-issue-dialog :deep(.tag-dialog__footer) {
  justify-content: space-between;
  align-items: center;
}
.similar-issue-search {
  display: grid;
  gap: var(--space-2);
}
.similar-issue-search__controls,
.similar-issue-footer-actions {
  display: flex;
  gap: var(--space-2);
}
.similar-issue-search__controls input {
  flex: 1;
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
.similar-issue-dialog .tag-button {
  white-space: nowrap;
}
.similar-issue-ai {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  font-size: var(--font-size-small);
}
.similar-issue-ai p {
  margin: var(--space-1) 0 var(--space-2);
  color: var(--fg-secondary);
}
.similar-issue-ai span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.similar-issue-ai__button {
  flex-shrink: 0;
  color: var(--fg-heading);
}
.similar-issue-results-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.similar-issue-results-heading h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
}
.similar-issue-results-heading .tag-check {
  gap: var(--space-2);
  color: var(--fg-secondary);
}
.similar-issue-caption,
.similar-issue-caution {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.similar-issue-results {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.similar-issue-result {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  cursor: pointer;
}
.similar-issue-result:hover {
  background: var(--bg-subtle);
}
.similar-issue-result:has(input:checked) {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.similar-issue-result input {
  flex-shrink: 0;
  width: var(--space-4);
  height: var(--space-4);
  margin-top: var(--space-1);
  accent-color: var(--link-color);
}
.similar-issue-result__content {
  flex: 1;
  min-width: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.similar-issue-result__heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.similar-issue-result__badges {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.similar-issue-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.similar-issue-badge--match {
  background: var(--bg-surface);
  color: var(--link-color);
}
.similar-issue-result__title {
  display: block;
  margin: var(--space-1) 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.similar-issue-result__description {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
}
.similar-issue-result__metadata,
.similar-issue-result__reasons {
  display: block;
  margin-top: var(--space-1);
}
.similar-issue-result__reasons {
  color: var(--link-color);
}
.similar-issue-result__resolution {
  display: block;
  margin-top: var(--space-2);
}
.similar-issue-caution {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.similar-issue-caution svg {
  flex-shrink: 0;
  width: var(--space-4);
  height: var(--space-4);
}
.similar-issue-selection {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.similar-issue-more {
  justify-self: start;
}
@media (max-width: 640px) {
  .similar-issue-heading :deep(.entity-icon) {
    display: none;
  }
  .similar-issue-heading h2 {
    font-size: var(--font-size-body);
  }
  .similar-issue-ai {
    flex-direction: column;
    align-items: stretch;
  }
  .similar-issue-results-heading,
  .similar-issue-result__heading {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
  }
  .similar-issue-result__badges {
    flex-wrap: wrap;
  }
  .similar-issue-dialog :deep(.tag-dialog__footer) {
    flex-direction: column;
    align-items: stretch;
  }
  .similar-issue-footer-actions {
    justify-content: flex-end;
  }
}
</style>
