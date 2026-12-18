<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ClipboardCheck, CalendarDays, CircleCheck, FileText, Play } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import LifecycleReadOnlyFields from './LifecycleReadOnlyFields.vue';
import { getIssueLifecycleStage } from '../../services/dataIssues';
import { ISSUE_LIFECYCLE, type IssueStage } from '../../services/issueLifecycle';
import { historyDate, historyVersion } from '../../services/dataIssueHistory';
import type { LifecycleStageDetails } from '../../services/generated/lifecycle_stage_details';
import type { HistoryField } from '../../services/generated/history_field';

const props = defineProps<{ issueId: number; stage: IssueStage }>();
const emit = defineEmits<{ close: [] }>();
const data = ref<LifecycleStageDetails | null>(null);
const loading = ref(true);
const error = ref('');
let request = 0;
const stage = computed(() => ISSUE_LIFECYCLE.find((entry) => entry.status === props.stage)!);
const icon = computed(
  () =>
    ({
      NEW: FileText,
      TRIAGE: ClipboardCheck,
      PLANNED: CalendarDays,
      IN_PROGRESS: Play,
      VERIFICATION: CircleCheck,
      CLOSED: CircleCheck,
    })[props.stage],
);
const history = computed(() => data.value?.history);
const fields = computed(() => {
  // Lead with the reviewed decision or agreed approach before the supporting context.
  const first =
    props.stage === 'VERIFICATION'
      ? [
          'resolution_summary',
          'closed_at',
          'closed_by',
          'verification_result',
          'verification_method',
          'verification_notes',
          'verification_comments',
        ]
      : props.stage === 'PLANNED'
        ? ['remediation_approach']
        : [];
  const captured =
    history.value?.captured_fields.filter((field) => !field.field.includes('.')) ?? [];
  const position = (field: HistoryField) => {
    const index = first.indexOf(field.field);
    return index < 0 ? first.length : index;
  };
  return captured.sort((left, right) => position(left) - position(right));
});
const groups = computed(() => {
  // Stable collection identities keep each historical action, subject and evidence record together.
  const result = new Map<string, { title: string; fields: HistoryField[] }>();
  for (const field of history.value?.captured_fields ?? []) {
    const parts = field.field.split('.');
    if (parts.length !== 3) continue;
    const key = `${parts[0]}.${parts[1]}`;
    const [title, label] = field.label.split(' / ');
    const group = result.get(key) ?? { title: title ?? '', fields: [] };
    group.fields.push({ ...field, label: label ?? field.label });
    result.set(key, group);
  }
  return [...result.entries()];
});
const metadata = computed(() => {
  // Actor, time and version belong to the selected saved transition, including a completed review.
  const entry = history.value;
  const version = entry?.current_version;
  return [
    ['Stage', stage.value.label],
    ['Recorded', version ? historyDate(entry?.event?.occurred_at ?? version.created_at) : null],
    ['Performed by', entry?.event?.actor_name ?? version?.actor_name],
    ['Version', version ? historyVersion(version.revision_number, version.status) : null],
  ].filter((row): row is [string, string] => typeof row[1] === 'string');
});
async function load() {
  // Switching issue/stage or closing the dialog invalidates all older pending reads.
  const current = ++request;
  loading.value = true;
  data.value = null;
  error.value = '';
  try {
    const response = await getIssueLifecycleStage(props.issueId, props.stage);
    if (current === request) data.value = response;
  } catch (caught) {
    if (current === request)
      error.value = caught instanceof Error ? caught.message : 'Could not load lifecycle details.';
  } finally {
    if (current === request) loading.value = false;
  }
}
watch(
  () => [props.issueId, props.stage],
  () => void load(),
  { immediate: true },
);
onBeforeUnmount(() => {
  request++;
});
</script>
<template>
  <MarketplaceDialog
    :title="stage.title"
    description="Read-only information captured during this lifecycle stage."
    aria-modal="true"
    wide
    class="lifecycle-stage-details"
    :class="{ 'lifecycle-stage-details--compact': props.stage === 'IN_PROGRESS' }"
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="lifecycle-stage-heading">
        <span class="lifecycle-stage-icon"><component :is="icon" aria-hidden="true" /></span>
        <div>
          <p class="lifecycle-stage-eyebrow">
            Lifecycle stage {{ ISSUE_LIFECYCLE.indexOf(stage) + 1 }} of {{ ISSUE_LIFECYCLE.length }}
          </p>
          <h2 :id="titleId">{{ stage.title }}</h2>
          <p :id="`${titleId}-description`">
            Read-only information captured during this lifecycle stage.
          </p>
        </div>
      </div>
    </template>
    <MarketplaceLoadingRows v-if="loading" label="Loading lifecycle details…" :rows="3" compact />
    <div v-else-if="error" class="tag-error" role="alert">
      {{ error }} <button type="button" class="tag-button" @click="load">Retry</button>
    </div>
    <p v-else-if="!history?.current_version" class="tag-notice" role="status">
      Historical details are not available for this lifecycle stage.
    </p>
    <template v-else>
      <dl class="lifecycle-stage-meta">
        <div v-for="[label, value] in metadata" :key="label">
          <dt>{{ label }}</dt>
          <dd>{{ value }}</dd>
        </div>
      </dl>
      <LifecycleReadOnlyFields :fields="fields" />
      <section v-for="[key, group] in groups" :key="key" class="lifecycle-stage-group">
        <h3>{{ group.title }}</h3>
        <LifecycleReadOnlyFields :fields="group.fields" />
      </section>
      <p v-if="!fields.length && !groups.length" class="tag-notice">
        No stage fields were recorded in this version.
      </p>
    </template>
    <template #footer
      ><button type="button" class="tag-button" @click="emit('close')">Close</button></template
    >
  </MarketplaceDialog>
</template>
<style scoped>
.lifecycle-stage-details {
  box-shadow: var(--typeahead-shadow);
}
.lifecycle-stage-details--compact {
  max-width: calc(var(--tag-management-width) - var(--space-9));
}
.lifecycle-stage-heading {
  display: flex;
  gap: var(--space-4);
  min-width: 0;
}
.lifecycle-stage-icon {
  display: grid;
  place-items: center;
  flex: none;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  border-radius: var(--radius-card);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.lifecycle-stage-icon svg {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.lifecycle-stage-heading p,
dt {
  color: var(--fg-secondary);
}
.lifecycle-stage-heading .lifecycle-stage-eyebrow {
  margin-bottom: var(--space-1);
  color: var(--entity-data-domain-color);
  font-size: var(--font-size-caption);
}
.lifecycle-stage-meta {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
.lifecycle-stage-meta div {
  min-width: 0;
}
dt {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.lifecycle-stage-group {
  border-top: var(--border-width) solid var(--border-subtle);
  padding-top: var(--space-4);
}
h3 {
  margin: 0 0 var(--space-3);
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
@media (max-width: 600px) {
  .lifecycle-stage-meta {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
