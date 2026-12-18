<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowRight, FileText, Info } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import { getIssueHistoryDetails } from '../../services/dataIssues';
import {
  historyDate,
  historyEventTitle,
  historyStatus,
  historyVersion,
} from '../../services/dataIssueHistory';
import { diffRevisionText } from '../../services/revisionTextDiff';
import type { IssueHistoryDetails } from '../../services/generated/issue_history_details';

const props = defineProps<{
  issueId: number;
  selection: { kind: 'event' | 'revision'; id: number };
}>();
const emit = defineEmits<{ close: [] }>();
const details = ref<IssueHistoryDetails | null>(null);
const loading = ref(true);
const error = ref('');
let request = 0;
async function load() {
  // A different selection or closed dialog must never receive a late comparison response.
  const current = ++request;
  details.value = null;
  error.value = '';
  loading.value = true;
  try {
    const result = await getIssueHistoryDetails(
      props.issueId,
      props.selection.kind,
      props.selection.id,
    );
    if (current === request) details.value = result;
  } catch (caught) {
    if (current === request)
      error.value = caught instanceof Error ? caught.message : 'Could not load history details.';
  } finally {
    if (current === request) loading.value = false;
  }
}
watch(
  () => [props.issueId, props.selection.kind, props.selection.id],
  () => void load(),
  { immediate: true },
);
onBeforeUnmount(() => {
  request++;
});
const summary = computed(() => {
  // Summary values come from the selected event/revision, not the live issue.
  const data = details.value;
  if (!data) return [];
  const event = data.event;
  const version = data.current_version;
  const date = event?.occurred_at ?? version?.created_at;
  return [
    ['Event', historyEventTitle(event?.event_type ?? version?.change_type ?? '')],
    ['Date and time', date ? historyDate(date) : null],
    [
      'Performed by',
      event?.actor_name ??
        version?.actor_name ??
        (event?.actor_kind === 'user' ? 'Not recorded' : 'System'),
    ],
    ['Source', data.source],
    [
      'Version',
      version
        ? `${historyVersion(version.revision_number, version.status)}${!data.previous_version ? ' (Baseline)' : ''}`
        : null,
    ],
    [
      'Previous version',
      data.previous_version
        ? historyVersion(data.previous_version.revision_number, data.previous_version.status)
        : null,
    ],
    ['Status at this version', version ? historyStatus(version.status) : null],
    ['Comment', event?.reason ?? version?.reason],
  ].filter((row): row is [string, string] => typeof row[1] === 'string' && row[1].length > 0);
});
const changes = computed(
  () =>
    details.value?.changes.map((change) => ({
      ...change,
      // Reuse the plain-text token diff; Vue escapes every segment instead of rendering audit HTML.
      segments:
        change.kind === 'text' && change.before !== null && change.after !== null
          ? diffRevisionText(change.before, change.after)
          : null,
    })) ?? [],
);
function display(value: string | null, kind: string): string {
  return value === null ? 'Not set' : kind === 'date' ? historyDate(value) : value;
}
</script>

<template>
  <MarketplaceDialog
    aria-modal="true"
    title="History details"
    description="Detailed information about this change and the fields that were updated."
    wide
    class="history-details"
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="history-heading">
        <span class="history-heading__icon"><FileText aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">History details</h2>
          <p :id="`${titleId}-description`">
            Detailed information about this change and the fields that were updated.
          </p>
        </div>
      </div>
    </template>
    <MarketplaceLoadingRows v-if="loading" label="Loading history details…" :rows="3" compact />
    <div v-else-if="error" role="alert" class="tag-error">
      {{ error }} <button type="button" class="tag-button" @click="load">Retry</button>
    </div>
    <template v-else-if="details">
      <section class="history-summary" aria-label="Event summary">
        <dl>
          <template v-for="[label, value] in summary" :key="label"
            ><dt>{{ label }}</dt>
            <dd>{{ value }}</dd></template
          >
        </dl>
      </section>
      <section
        v-if="details.captured_fields.length"
        class="history-section"
        aria-labelledby="history-captured-title"
      >
        <h3 id="history-captured-title">Information captured</h3>
        <dl class="history-captured">
          <div v-for="field in details.captured_fields" :key="field.field">
            <dt>{{ field.label }}</dt>
            <dd>{{ display(field.value, field.kind ?? 'value') }}</dd>
          </div>
        </dl>
      </section>
      <section class="history-section" aria-labelledby="history-changes-title">
        <header class="history-changes-heading">
          <h3 id="history-changes-title">Field changes ({{ changes.length }})</h3>
          <div class="history-legend" aria-label="Change legend">
            <span><i class="history-swatch history-swatch--added" />Added</span>
            <span><i class="history-swatch history-swatch--removed" />Removed</span>
            <span><i class="history-swatch" />Unchanged</span>
          </div>
        </header>
        <p v-if="!changes.length" class="history-message">
          No field-level changes were recorded for this event.
        </p>
        <div class="history-change-list">
          <article v-for="change in changes" :key="change.field" class="history-change">
            <h4>{{ change.label }}</h4>
            <div class="history-comparison">
              <div>
                <span class="history-caption">Old value</span>
                <div
                  class="history-value history-value--old"
                  :class="{ 'history-value--inline': change.segments }"
                >
                  <template v-if="change.segments"
                    ><template v-for="(segment, index) in change.segments" :key="index"
                      ><del v-if="segment.kind === 'deleted'">{{ segment.text }}</del
                      ><span v-else-if="segment.kind === 'unchanged'">{{
                        segment.text
                      }}</span></template
                    ></template
                  >
                  <del v-else-if="change.before !== null">{{
                    display(change.before, change.kind ?? 'value')
                  }}</del
                  ><span v-else>Not set</span>
                </div>
              </div>
              <ArrowRight class="history-arrow" :size="18" aria-hidden="true" />
              <div>
                <span class="history-caption">New value</span>
                <div
                  class="history-value history-value--new"
                  :class="{ 'history-value--inline': change.segments }"
                >
                  <template v-if="change.segments"
                    ><template v-for="(segment, index) in change.segments" :key="index"
                      ><ins v-if="segment.kind === 'added'">{{ segment.text }}</ins
                      ><span v-else-if="segment.kind === 'unchanged'">{{
                        segment.text
                      }}</span></template
                    ></template
                  >
                  <ins v-else-if="change.after !== null">{{
                    display(change.after, change.kind ?? 'value')
                  }}</ins
                  ><span v-else>Not set</span>
                </div>
              </div>
            </div>
          </article>
        </div>
      </section>
      <section
        v-if="details.additional_information.length"
        class="history-section"
        aria-labelledby="history-additional-title"
      >
        <h3 id="history-additional-title">Additional information</h3>
        <div
          v-for="message in details.additional_information"
          :key="message"
          class="history-information"
        >
          <Info :size="20" aria-hidden="true" />
          <p>{{ message }}</p>
        </div>
      </section>
    </template>
    <template #footer
      ><button type="button" class="tag-button" @click="emit('close')">Close</button></template
    >
  </MarketplaceDialog>
</template>

<style scoped>
.history-details {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  font-size: var(--font-size-small);
}
.history-details :deep(.tag-dialog__heading),
.history-details :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.history-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  min-width: 0;
}
.history-heading__icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  border-radius: var(--radius-card);
  color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
}
.history-heading__icon svg {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.history-heading p,
.history-message {
  color: var(--fg-secondary);
}
.history-summary,
.history-change {
  padding: var(--space-3);
  background: var(--bg-canvas);
  border-radius: var(--radius-md);
}
.history-summary dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--space-2) var(--space-4);
  margin: 0;
}
dt,
dd,
h4,
p {
  margin: 0;
}
dd,
.history-value,
h4 {
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
dt,
.history-caption {
  color: var(--fg-secondary);
}
.history-section {
  border-top: var(--border-width) solid var(--border-subtle);
  padding-top: var(--space-4);
}
h3 {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-card-title);
  color: var(--fg-heading);
}
.history-captured {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
}
.history-captured dt {
  font-size: var(--font-size-caption);
}
.history-captured dd {
  margin-top: var(--space-1);
}
.history-changes-heading {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.history-legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.history-swatch {
  display: inline-block;
  width: var(--space-3);
  height: var(--space-3);
  margin-right: var(--space-1);
  background: var(--border-default);
  border-radius: var(--radius-sm);
}
.history-swatch--added {
  background: var(--revision-added-background);
  border: var(--border-width) solid var(--revision-added-color);
}
.history-swatch--removed {
  background: var(--revision-deleted-background);
  border: var(--border-width) solid var(--revision-deleted-color);
}
.history-change-list {
  display: grid;
  gap: var(--space-2);
}
.history-change {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--space-4);
}
h4 {
  font-size: var(--font-size-small);
  color: var(--fg-heading);
}
.history-comparison {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  min-width: 0;
}
.history-caption {
  display: block;
  font-size: var(--font-size-caption);
  margin-bottom: var(--space-1);
}
.history-value {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
}
.history-value--old,
del {
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
}
.history-value--new,
ins {
  background: var(--revision-added-background);
  color: var(--revision-added-color);
}
.history-value--inline {
  background: var(--bg-surface);
  color: var(--fg-primary);
}
ins {
  text-decoration: underline;
}
del {
  text-decoration: line-through;
}
.history-arrow {
  color: var(--fg-muted);
  align-self: center;
}
.history-information {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  margin-top: var(--space-2);
  border-radius: var(--radius-md);
  color: var(--status-info);
  background: var(--status-info-bg);
  font-size: var(--font-size-small);
}
.history-information svg {
  flex-shrink: 0;
}
@media (max-width: 600px) {
  .history-summary dl,
  .history-change,
  .history-captured,
  .history-comparison {
    grid-template-columns: minmax(0, 1fr);
  }
  .history-summary dd {
    margin-bottom: var(--space-2);
  }
  .history-arrow {
    transform: rotate(90deg);
    justify-self: center;
  }
  .history-heading {
    gap: var(--space-2);
  }
}
</style>
