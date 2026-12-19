<script setup lang="ts">
// Revision changes: explains what changed from one Business Term revision to the
// next, using the historical snapshots returned by the revision comparison API.
import { computed } from 'vue';
import { Minus, Plus, X } from '@lucide/vue';
import type { RevisionComparisonResponse } from '../../services/businessTerms';
import type { ComparedRevision } from '../../services/generated/compared_revision';
import { diffRevisionText, type TextDiffSegment } from '../../services/revisionTextDiff';
import RetryNotice from '../shared/RetryNotice.vue';

const props = defineProps<{
  comparison: RevisionComparisonResponse | null;
  loading?: boolean;
  error?: string;
  retrying?: boolean;
  pinned?: boolean;
  headingId: string;
}>();
defineEmits<{ close: []; retry: [] }>();

// Each revision is described by its number and lifecycle state, as in the history list.
const stateLabels: Record<ComparedRevision['state'], string> = {
  draft: 'Draft',
  published: 'Published',
  superseded: 'Superseded',
  discarded: 'Discarded',
};
const describe = (revision: ComparedRevision) =>
  `Version ${revision.revision_number} · ${stateLabels[revision.state]}`;

// The newer revision's own timestamp and editor explain who made these changes.
const updated = computed(() => {
  const newer = props.comparison?.newer;
  if (!newer) return '';
  const date = new Date(newer.created_at);
  const day = Number.isNaN(date.getTime())
    ? 'Date not recorded'
    : new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(
        date,
      );
  // Integration authors are distinct from accountable human owners; retain their recorded identity.
  const editor =
    newer.created_by?.display_name ||
    (newer.creator_agent_id == null ? undefined : `External agent #${newer.creator_agent_id}`);
  return `${day} · ${editor ? `Updated by ${editor}` : 'Editor not recorded'}`;
});

// Paragraph breaks stay outside highlights so only changed wording is marked.
const withPlainLineBreaks = (segments: TextDiffSegment[]): TextDiffSegment[] =>
  segments.flatMap((segment) =>
    segment.kind === 'unchanged'
      ? [segment]
      : segment.text
          .split(/(\n+)/)
          .filter(Boolean)
          .map((text) => ({ kind: /^\n+$/.test(text) ? 'unchanged' : segment.kind, text })),
  );

// Changed text fields are shown inline with their word-level differences.
interface FieldDiff {
  key: string;
  label: string;
  segments: TextDiffSegment[];
}
const fields = computed<FieldDiff[]>(() => {
  const comparison = props.comparison;
  if (!comparison?.newer) return [];
  const result: FieldDiff[] = [];
  if (comparison.name)
    result.push({
      key: 'name',
      label: 'Name',
      segments: diffRevisionText(comparison.name.before, comparison.name.after),
    });
  if (comparison.kind)
    result.push({
      key: 'kind',
      label: 'Kind',
      segments: diffRevisionText(comparison.kind.before, comparison.kind.after),
    });
  if (comparison.definition)
    result.push({
      key: 'definition',
      label: 'Description',
      segments: diffRevisionText(comparison.definition.before, comparison.definition.after),
    });
  // Custom properties keep each value on its own line for a consistent before/after view.
  for (const property of comparison.properties)
    result.push({
      key: `property:${property.name}`,
      label: property.name,
      segments: diffRevisionText(property.before.join('\n'), property.after.join('\n')),
    });
  return result.map((field) => ({ ...field, segments: withPlainLineBreaks(field.segments) }));
});

// Both kinds of relationship use the same accessible added and removed labels.
const relationships = computed(() => {
  const comparison = props.comparison;
  const sections = [
    { title: 'Term relationships', changes: comparison?.term_relationships },
    { title: 'Data product relationships', changes: comparison?.data_product_relationships },
  ];
  return sections.flatMap(({ title, changes }) => {
    if (!changes) return [];
    // Term relationships show the predicate and target in the direction recorded by this Term.
    const label = (item: NonNullable<typeof changes.added>[number]) =>
      'object_name' in item
        ? `${item.type_label} ${item.object_name}${item.is_critical ? ' (Critical)' : ''}`
        : item.name;
    const added = (changes.added ?? []).map((item) => ({ id: item.id, label: label(item) }));
    const removed = (changes.removed ?? []).map((item) => ({ id: item.id, label: label(item) }));
    if (changes.available && !added.length && !removed.length) return [];
    return [
      { title, available: changes.available, reason: changes.unavailable_reason, added, removed },
    ];
  });
});

const countLabel = computed(() => {
  const count = props.comparison?.changed_field_count ?? 0;
  return `${count} ${count === 1 ? 'field' : 'fields'} changed`;
});
const unchanged = computed(
  () => !!props.comparison?.newer && !fields.value.length && !relationships.value.length,
);
</script>

<template>
  <article class="revision-comparison" :aria-busy="loading">
    <header class="revision-comparison__header">
      <div class="revision-comparison__heading">
        <h2 :id="headingId">Revision changes</h2>
        <template v-if="comparison && !loading && !error">
          <p class="revision-comparison__term">
            {{ comparison.newer?.name ?? comparison.older.name }}
          </p>
          <p class="revision-comparison__versions">
            <span>{{ describe(comparison.older) }}</span>
            <template v-if="comparison.newer">
              <span aria-hidden="true">→</span>
              <span class="sr-only">compared with</span>
              <span>{{ describe(comparison.newer) }}</span>
            </template>
          </p>
          <p v-if="updated" class="revision-comparison__meta">{{ updated }}</p>
        </template>
      </div>
      <button
        type="button"
        class="icon-button revision-comparison__close"
        aria-label="Close revision changes"
        @click="$emit('close')"
      >
        <X aria-hidden="true" />
      </button>
    </header>

    <div v-if="loading" class="revision-comparison__skeleton" role="status">
      <span class="sr-only">Loading revision changes…</span>
      <span v-for="bar in 4" :key="bar" aria-hidden="true" />
    </div>

    <RetryNotice
      v-else-if="error"
      class="revision-comparison__error"
      :message="error"
      :pending="retrying"
      @retry="$emit('retry')"
    />

    <template v-else-if="comparison">
      <p v-if="!comparison.newer" class="revision-comparison__empty">
        No later revision to compare.
      </p>
      <template v-else>
        <ul v-if="!unchanged" class="revision-comparison__legend" aria-label="Legend">
          <li class="revision-comparison__legend-item revision-comparison__legend-item--deleted">
            <span class="revision-comparison__symbol"><Minus aria-hidden="true" /></span>Deleted
          </li>
          <li class="revision-comparison__legend-item revision-comparison__legend-item--added">
            <span class="revision-comparison__symbol"><Plus aria-hidden="true" /></span>Added
          </li>
        </ul>

        <p v-if="unchanged" class="revision-comparison__empty">
          No changes between these revisions.
        </p>

        <section
          v-for="field in fields"
          :key="field.key"
          class="revision-comparison__section"
          :aria-label="field.label"
        >
          <h3>{{ field.label }}</h3>
          <p class="revision-comparison__text">
            <template v-for="(segment, index) in field.segments" :key="index">
              <del v-if="segment.kind === 'deleted'" class="revision-comparison__deleted"
                ><span class="sr-only">Deleted: </span>{{ segment.text }}</del
              ><ins v-else-if="segment.kind === 'added'" class="revision-comparison__added"
                ><span class="sr-only">Added: </span>{{ segment.text }}</ins
              ><span v-else>{{ segment.text }}</span>
            </template>
          </p>
        </section>

        <section
          v-for="section in relationships"
          :key="section.title"
          class="revision-comparison__section"
          :aria-label="section.title"
        >
          <h3>{{ section.title }}</h3>
          <p v-if="!section.available" class="revision-comparison__unavailable">
            {{ section.reason || 'Relationship history is unavailable.' }}
          </p>
          <ul v-else class="revision-comparison__chips">
            <li
              v-for="item in section.removed"
              :key="`removed-${item.id}`"
              class="revision-comparison__chip revision-comparison__chip--removed"
            >
              <Minus aria-hidden="true" /><span class="sr-only">Removed: </span
              ><del>{{ item.label }}</del>
            </li>
            <li
              v-for="item in section.added"
              :key="`added-${item.id}`"
              class="revision-comparison__chip revision-comparison__chip--added"
            >
              <Plus aria-hidden="true" /><span class="sr-only">Added: </span>{{ item.label }}
            </li>
          </ul>
        </section>
      </template>
    </template>

    <footer v-if="comparison?.newer && !loading && !error" class="revision-comparison__footer">
      <span>{{ countLabel }}</span>
      <span v-if="pinned">Pinned open · Press Esc or close to dismiss</span>
      <span v-else>Hover to preview · Click version to keep open</span>
    </footer>
  </article>
</template>

<style scoped>
.revision-comparison {
  display: grid;
  gap: var(--space-5);
  color: var(--fg-primary);
}
.revision-comparison__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
}
.revision-comparison__heading {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
}
.revision-comparison__heading h2 {
  margin: 0;
  color: var(--entity-glossary-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.revision-comparison__term {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
  overflow-wrap: anywhere;
}
.revision-comparison__versions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.revision-comparison__versions [aria-hidden='true'] {
  color: var(--entity-glossary-color);
}
.revision-comparison__meta {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.revision-comparison__close {
  margin: calc(var(--space-2) * -1) calc(var(--space-2) * -1) 0 0;
}
.revision-comparison__close svg {
  width: var(--space-5);
  height: var(--space-5);
}
.revision-comparison__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  margin: 0;
  padding: 0 0 var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
  list-style: none;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.revision-comparison__legend-item {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.revision-comparison__symbol {
  display: inline-grid;
  place-items: center;
  width: var(--space-5);
  height: var(--space-5);
  border-radius: var(--radius-pill);
}
.revision-comparison__symbol svg {
  width: var(--space-4);
  height: var(--space-4);
}
.revision-comparison__legend-item--deleted .revision-comparison__symbol {
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
}
.revision-comparison__legend-item--added .revision-comparison__symbol {
  background: var(--revision-added-background);
  color: var(--revision-added-color);
}
.revision-comparison__section {
  display: grid;
  gap: var(--space-3);
  padding-bottom: var(--space-5);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.revision-comparison__section h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.revision-comparison__text {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.revision-comparison__deleted,
.revision-comparison__added {
  padding: 0.1em 0.2em;
  border-radius: var(--radius-sm);
  box-decoration-break: clone;
}
.revision-comparison__deleted {
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
  text-decoration: line-through;
}
.revision-comparison__added {
  margin-left: 0.25em;
  background: var(--revision-added-background);
  color: var(--revision-added-color);
  text-decoration: none;
}
.revision-comparison__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.revision-comparison__chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-3);
  border: var(--border-width) solid currentcolor;
  border-radius: var(--radius-pill);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.revision-comparison__chip svg {
  width: var(--space-4);
  height: var(--space-4);
}
.revision-comparison__chip--added {
  border-color: color-mix(in srgb, var(--revision-added-color) 30%, transparent);
  background: var(--revision-added-background);
  color: var(--revision-added-color);
}
.revision-comparison__chip--removed {
  border-color: color-mix(in srgb, var(--revision-deleted-color) 30%, transparent);
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
}
.revision-comparison__chip--removed del {
  text-decoration: line-through;
}
.revision-comparison__unavailable,
.revision-comparison__empty {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.revision-comparison__footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.revision-comparison__footer span:first-child {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.revision-comparison__skeleton {
  display: grid;
  gap: var(--space-3);
}
.revision-comparison__skeleton span[aria-hidden='true'] {
  height: var(--space-4);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  animation: revision-comparison-pulse 1.4s ease-in-out infinite;
}
.revision-comparison__skeleton span[aria-hidden='true']:nth-child(3) {
  width: 70%;
}
.revision-comparison__skeleton span[aria-hidden='true']:last-child {
  width: 45%;
}
.revision-comparison__error {
  padding: 0;
}
@keyframes revision-comparison-pulse {
  50% {
    opacity: 0.5;
  }
}
@media (prefers-reduced-motion: reduce) {
  .revision-comparison__skeleton span[aria-hidden='true'] {
    animation: none;
  }
}
</style>
