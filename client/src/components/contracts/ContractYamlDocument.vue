<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { ArrowUp, ArrowDown } from '@lucide/vue';
import type { DeclarationSection } from '../../services/generated/declaration_section';
import { contractYamlDiff, yamlLines, yamlParts } from '../../services/contractYamlDiff';
const props = defineProps<{
  mode: 'yaml' | 'changes';
  text: string;
  baseText?: string;
  filename: string;
  targetLabel: string;
  baseLabel: string;
  sections: DeclarationSection[];
  baseSections?: DeclarationSection[];
  searchable?: boolean;
  comparisonReady: boolean;
  standard?: 'ODPS' | 'ODCS';
}>();
const editor = ref<HTMLElement | null>(null);
const currentChange = ref(0);
const selectedSection = ref('');
const expanded = ref(new Set<number>());
const limit = ref(1000);
// The DUC keeps its search query while selected revision requests replace the document.
const query = defineModel<string>('query', { default: '' });
const matchIndex = ref(-1);
const contentsOpen = ref(!matchMedia('(max-width: 720px)').matches);
// Presentation reads the immutable strings; copying and downloading remain the parent's responsibility.
const lines = computed(() => yamlLines(props.text));
const diff = computed(() =>
  props.mode === 'changes' && props.comparisonReady
    ? contractYamlDiff(props.baseText ?? '', props.text, props.baseSections, props.sections)
    : null,
);
const sections = computed(() => [
  ...new Map(
    [...(props.mode === 'changes' ? (props.baseSections ?? []) : []), ...props.sections].map(
      (item) => [item.key, item],
    ),
  ).values(),
]);
const summaries = computed(() =>
  sections.value.map((section) => {
    const groups = new Set(
      diff.value?.rows
        .filter((row) => row.group !== null && row.section === section.key)
        .map((row) => row.group) ?? [],
    );
    // Duplicate or invalid anchors cannot support a truthful section count.
    const ambiguous = [props.sections, props.baseSections ?? []].some((anchors) =>
      anchors.some(
        (anchor) =>
          anchor.key === section.key &&
          (!Number.isInteger(anchor.line) ||
            anchor.line < 1 ||
            anchors.filter((other) => other.line === anchor.line).length > 1),
      ),
    );
    return {
      ...section,
      count: ambiguous ? undefined : groups.size,
      first: groups.values().next().value ?? undefined,
    };
  }),
);
const changedNames = computed(() =>
  summaries.value
    .filter((item) => item.count)
    .map((item) => item.label)
    .join(', '),
);
const items = computed(() => {
  // Collapse only the middle of unchanged runs, preserving three context lines beside every edit.
  const rows = diff.value?.rows ?? [];
  const result: (
    { kind: 'row'; index: number } | { kind: 'fold'; index: number; count: number }
  )[] = [];
  for (let index = 0; index < rows.length;) {
    if (rows[index].kind !== 'unchanged') {
      result.push({ kind: 'row', index: index++ });
      continue;
    }
    let end = index;
    while (end < rows.length && rows[end].kind === 'unchanged') end++;
    const first = index === 0 ? index : index + 3;
    const last = end === rows.length ? end : end - 3;
    if (last - first > 3) {
      while (index < first) result.push({ kind: 'row', index: index++ });
      result.push({ kind: 'fold', index: first, count: last - first });
      if (expanded.value.has(first)) {
        while (index < last) result.push({ kind: 'row', index: index++ });
      }
      index = last;
    }
    while (index < end) result.push({ kind: 'row', index: index++ });
  }
  return result;
});
const visibleItems = computed(() => items.value.slice(0, limit.value));
const searchableLines = computed(() =>
  props.mode === 'yaml'
    ? lines.value.map((text, index) => ({ text, index }))
    : visibleItems.value.flatMap((item) =>
        item.kind === 'row' ? [{ text: diff.value!.rows[item.index].text, index: item.index }] : [],
      ),
);
const matches = computed(() =>
  query.value
    ? searchableLines.value
        .filter((line) => line.text.toLowerCase().includes(query.value.toLowerCase()))
        .map((line) => line.index)
    : [],
);
const matchSet = computed(() => new Set(matches.value));
async function expandContext(index: number) {
  // Keep the document viewport stable when readers reveal retained context above or below a change.
  const top = editor.value?.scrollTop ?? 0;
  const left = editor.value?.scrollLeft ?? 0;
  if (expanded.value.has(index)) expanded.value.delete(index);
  else expanded.value.add(index);
  await nextTick();
  if (editor.value) {
    editor.value.scrollTop = top;
    editor.value.scrollLeft = left;
  }
}
function scrollTo(index: number) {
  // Scrolling stays instant so reduced-motion preferences are respected in both viewers.
  editor.value
    ?.querySelector<HTMLElement>(`[data-line="${index}"]`)
    ?.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
}
async function navigateChange(index: number) {
  // Navigation wraps consistently and can reveal a change beyond the initial rendering budget.
  if (!diff.value?.groups.length) return;
  currentChange.value = (index + diff.value.groups.length) % diff.value.groups.length;
  const row = diff.value.groups[currentChange.value];
  const position = items.value.findIndex((item) => item.kind === 'row' && item.index === row);
  if (position >= limit.value) limit.value = position + 100;
  await nextTick();
  scrollTo(row);
}
async function navigateSection(key: string, line: number, group?: number) {
  // A changed section jumps to its first edit; clean YAML uses the published section anchor.
  selectedSection.value = key;
  if (props.mode === 'changes') {
    if (group !== undefined) await navigateChange(group);
  } else {
    limit.value = Math.max(limit.value, line + 100);
    await nextTick();
    scrollTo(line - 1);
  }
}
async function search(direction = 1) {
  // Search highlights complete matching rows and cycles through the currently displayed comparison content.
  if (!matches.value.length) return;
  matchIndex.value =
    matchIndex.value < 0
      ? direction > 0
        ? 0
        : matches.value.length - 1
      : (matchIndex.value + direction + matches.value.length) % matches.value.length;
  const line = matches.value[matchIndex.value];
  if (props.mode === 'yaml') limit.value = Math.max(limit.value, line + 100);
  await nextTick();
  scrollTo(line);
}
watch([query, () => props.text, () => props.baseText, () => props.mode], () => {
  matchIndex.value = -1;
});
watch(
  diff,
  async () => {
    // A new pair resets disclosures and positions the document at the first real change.
    expanded.value = new Set();
    limit.value = 1000;
    currentChange.value = 0;
    if (diff.value?.groups.length) await navigateChange(0);
  },
  { immediate: true },
);
</script>
<template>
  <div class="contract-document-workspace">
    <aside class="contract-document-sidebar">
      <div v-if="searchable" class="contract-search">
        <input
          v-model="query"
          :aria-label="mode === 'yaml' ? 'Search within YAML' : 'Search in changes'"
          :placeholder="mode === 'yaml' ? 'Search within YAML…' : 'Search in changes…'"
          @keydown.enter.prevent="search($event.shiftKey ? -1 : 1)"
        />
        <div>
          <span aria-live="polite">{{ matches.length }} matching lines</span
          ><button type="button" class="text-link" :disabled="!matches.length" @click="search(-1)">
            Previous match</button
          ><button type="button" class="text-link" :disabled="!matches.length" @click="search()">
            Next match
          </button>
        </div>
      </div>
      <details
        :open="contentsOpen"
        @toggle="contentsOpen = ($event.target as HTMLDetailsElement).open"
      >
        <summary>{{ mode === 'yaml' ? 'Contents' : 'Changes by section' }}</summary>
        <nav :aria-label="mode === 'yaml' ? 'Declaration contents' : 'Changes by section'">
          <button
            v-for="item in summaries"
            :key="item.key"
            type="button"
            :disabled="mode === 'changes' && !item.count"
            :aria-label="
              mode === 'changes' && comparisonReady && item.count !== undefined
                ? `${item.label}: ${item.count} change groups`
                : undefined
            "
            :aria-current="selectedSection === item.key ? 'location' : undefined"
            @click="navigateSection(item.key, item.line, item.first)"
          >
            {{ item.label
            }}<span v-if="mode === 'changes' && comparisonReady && item.count !== undefined">{{
              item.count
            }}</span>
          </button>
        </nav>
      </details>
      <slot name="checks" />
    </aside>
    <section
      class="contract-document"
      :aria-label="mode === 'yaml' ? 'Immutable declaration' : 'Unified YAML changes'"
    >
      <header>
        <h3>{{ filename }}</h3>
        <div v-if="diff?.groups.length" class="contract-change-navigation">
          <button
            type="button"
            class="button button-secondary"
            aria-label="Previous change"
            @click="navigateChange(currentChange - 1)"
          >
            <ArrowUp aria-hidden="true" /><span>Previous change</span></button
          ><button
            type="button"
            class="button button-secondary"
            aria-label="Next change"
            @click="navigateChange(currentChange + 1)"
          >
            <ArrowDown aria-hidden="true" /><span>Next change</span></button
          ><span aria-live="polite">{{ currentChange + 1 }} of {{ diff.groups.length }}</span>
        </div>
      </header>
      <div v-if="diff && diff.groups.length" class="contract-change-summary" role="status">
        <strong
          >{{ diff.groups.length }} {{ diff.groups.length === 1 ? 'change' : 'changes' }}</strong
        ><span>+{{ diff.additions }} additions</span><span>−{{ diff.removals }} removals</span
        ><span v-if="changedNames">Changed in {{ changedNames }}</span>
      </div>
      <p v-if="diff?.coarse" class="contract-document-message">
        Large rewrite: showing a coarser line comparison. All source lines are preserved; long-line
        token highlighting is limited.
      </p>
      <div v-if="mode === 'changes' && !comparisonReady" class="contract-document-message">
        <slot name="comparison-state" />
      </div>
      <p v-else-if="diff && !diff.groups.length" class="contract-document-message">
        No YAML changes between {{ baseLabel }} and {{ targetLabel }}.
      </p>
      <div
        v-else
        ref="editor"
        role="region"
        class="contract-editor product-contract-editor odcs-editor"
        tabindex="0"
        :aria-label="
          mode === 'yaml'
            ? `Complete read-only ${standard ?? 'contract'} YAML`
            : `Read-only unified YAML changes from ${baseLabel} to ${targetLabel}`
        "
      >
        <template v-if="mode === 'yaml'"
          ><p v-if="!lines.length" class="contract-document-message">
            This revision contains empty YAML.
          </p>
          <pre
            v-else
          ><code><span v-for="(line, index) in lines.slice(0, limit)" :key="index" class="contract-yaml-line" :class="{ 'yaml-match': matchSet.has(index) }" :data-line="index"><span class="contract-line-number" aria-hidden="true">{{ index + 1 }}</span><span :class="{ 'contract-yaml-comment': line.trimStart().startsWith('#') }">{{ yamlParts(line).prefix }}<span class="contract-yaml-key">{{ yamlParts(line).key }}</span><span :class="{ 'contract-yaml-string': yamlParts(line).value.trimStart().startsWith('&quot;') }">{{ yamlParts(line).value }}</span></span></span></code></pre>
          <button
            v-if="lines.length > limit"
            type="button"
            class="contract-fold"
            @click="limit += 1000"
          >
            Show next {{ Math.min(1000, lines.length - limit) }} YAML lines ({{ lines.length }}
            total)
          </button></template
        >
        <template v-else-if="diff">
          <p class="sr-only">
            Line numbers: base, then target. Minus means removed; plus means added.
          </p>
          <div class="contract-diff-rows">
            <template v-for="item in visibleItems" :key="`${item.kind}-${item.index}`">
              <button
                v-if="item.kind === 'fold'"
                type="button"
                class="contract-fold"
                :aria-expanded="expanded.has(item.index)"
                @click="expandContext(item.index)"
              >
                {{ expanded.has(item.index) ? 'Hide' : 'Show' }} {{ item.count }} unchanged lines
              </button>
              <div
                v-else
                class="contract-yaml-line contract-diff-row"
                :class="[
                  `contract-diff-${diff.rows[item.index].kind}`,
                  { 'yaml-match': matchSet.has(item.index) },
                ]"
                :data-line="item.index"
                :data-change="diff.rows[item.index].group"
                :aria-label="
                  diff.rows[item.index].kind === 'unchanged'
                    ? undefined
                    : `${diff.rows[item.index].kind} line`
                "
              >
                <span class="contract-line-number" aria-hidden="true">{{
                  diff.rows[item.index].oldLine
                }}</span
                ><span class="contract-line-number" aria-hidden="true">{{
                  diff.rows[item.index].newLine
                }}</span
                ><span class="contract-diff-marker" aria-hidden="true">{{
                  diff.rows[item.index].kind === 'removed'
                    ? '−'
                    : diff.rows[item.index].kind === 'added'
                      ? '+'
                      : ' '
                }}</span
                ><code
                  ><span
                    v-for="(part, index) in diff.rows[item.index].parts"
                    :key="index"
                    :class="{ 'contract-diff-token': part.changed }"
                    >{{ part.text }}</span
                  ></code
                >
              </div>
            </template>
          </div>
          <button
            v-if="items.length > limit"
            type="button"
            class="contract-fold"
            @click="limit += 1000"
          >
            Show more comparison lines
          </button>
          <p
            v-if="diff.finalNewline"
            class="contract-document-message"
            :data-line="diff.rows.length ? diff.rows.length - 1 : 0"
          >
            Final newline {{ diff.finalNewline }} in {{ targetLabel }}.
          </p>
        </template>
      </div>
    </section>
  </div>
</template>
<style scoped>
.contract-document-workspace {
  display: grid;
  grid-template-columns: var(--layout-sidebar-filter) minmax(0, 1fr);
  flex: 1;
  min-height: 0;
  gap: var(--space-3);
  padding: 0 var(--space-5) var(--space-4);
}
.contract-document-sidebar {
  min-height: 0;
  overflow: auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.contract-document-sidebar details {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.contract-document-sidebar summary {
  padding-bottom: var(--space-2);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.contract-document-sidebar nav {
  display: grid;
  gap: var(--space-1);
}
.contract-document-sidebar nav button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: var(--space-7);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
}
.contract-document-sidebar nav button:hover {
  background: var(--bg-hover);
}
.contract-document-sidebar nav button:disabled {
  color: var(--fg-muted);
}
.contract-document-sidebar nav button[aria-current] {
  border-left: var(--space-1) solid var(--link-color);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.contract-document {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.contract-document header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
}
.contract-document h3 {
  margin: 0;
  font-size: var(--font-size-caption);
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.contract-change-navigation,
.contract-change-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.contract-change-navigation .button {
  min-height: var(--space-7);
  padding: var(--space-2);
  font-size: inherit;
}
.contract-change-navigation svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
}
.contract-change-summary {
  padding: var(--space-2) var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.contract-editor {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  background: var(--bg-canvas);
}
.contract-editor pre {
  margin: 0;
  padding-block: var(--space-3);
  font-size: var(--font-size-caption);
  line-height: 1.6;
  tab-size: 2;
}
.contract-yaml-line {
  display: flex;
  min-width: max-content;
  padding-right: var(--space-4);
  white-space: pre;
}
.contract-line-number {
  display: inline-block;
  width: var(--space-8);
  flex-shrink: 0;
  padding-right: var(--space-3);
  color: var(--fg-muted);
  text-align: end;
  user-select: none;
}
.contract-yaml-key {
  color: var(--status-info);
  font-weight: var(--font-weight-semibold);
}
/* Comments and quoted values retain the existing clean-YAML syntax treatment. */
.contract-yaml-comment {
  color: var(--fg-muted);
}
.contract-yaml-string {
  color: var(--link-color);
}
.contract-diff-rows {
  display: grid;
  min-width: max-content;
  padding-block: var(--space-2);
  font-size: var(--font-size-caption);
  line-height: 1.6;
}
.contract-diff-marker {
  width: var(--space-4);
  flex-shrink: 0;
  text-align: center;
  user-select: none;
}
.contract-diff-removed {
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
}
.contract-diff-added {
  background: var(--revision-added-background);
  color: var(--revision-added-color);
}
.contract-diff-token {
  background: color-mix(in srgb, currentColor 20%, transparent);
  font-weight: var(--font-weight-semibold);
}
.contract-fold {
  display: block;
  width: 100%;
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
  border-radius: 0;
  background: var(--border-subtle);
  color: var(--fg-secondary);
  font: inherit;
  text-align: start;
}
.contract-document-message {
  padding: var(--space-3);
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.contract-search {
  display: grid;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}
.contract-search input {
  width: 100%;
  min-width: 0;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.contract-search > div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
/* Search controls stay compact so section navigation remains visible beside the document. */
.contract-search .text-link {
  min-height: var(--space-6);
  padding: 0;
  font: inherit;
}
.contract-search > div > span {
  flex-basis: 100%;
}
.yaml-match {
  outline: var(--border-width) solid var(--status-warning);
  outline-offset: calc(-1 * var(--border-width));
  background: var(--status-warning-bg);
}
button:focus-visible,
input:focus-visible,
summary:focus-visible,
.contract-editor:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 720px) {
  .contract-document-workspace {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(18rem, 1fr);
    min-height: 26rem;
    flex-shrink: 0;
    padding-inline: var(--space-3);
  }
  .contract-document-sidebar {
    max-height: 22dvh;
  }
  .contract-change-navigation .button span {
    display: none;
  }
}
</style>
