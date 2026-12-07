<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { anchoredPanel } from '../shared/anchoredPanel';
import type { FilterGroupDecision } from '../../services/generated/filter_group_decision';
import type { GroupRead } from '../../services/generated/group_read';

const props = defineProps<{
  row: FilterGroupDecision;
  group: GroupRead;
  domainName: (id: number | null) => string;
}>();
const trigger = ref<HTMLButtonElement>();
const panel = ref<HTMLElement>();
const open = ref(false);
const pinned = ref(false);
const panelId = useId();
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let restoringFocus = false;
const state = computed(() => props.row.state ?? 'pending');
const label = computed(() => state.value.charAt(0).toUpperCase() + state.value.slice(1));
const tone = computed(() =>
  state.value === 'included'
    ? 'success'
    : state.value === 'conflicting'
      ? 'danger'
      : state.value === 'pending'
        ? 'warning'
        : 'neutral',
);
const explanation = computed(() => {
  // Describe the actual source relationship and scan outcome without exposing evaluator diagnostics.
  const { row, group } = props;
  const parent = group.source_rule;
  if (row.decision.filter_group_id !== group.id || !parent)
    return [
      `${row.container.name} is outside the scope of the “${group.name}” Filter Group. It is shown for reference only.`,
    ];
  const patterns = parent.rules.map((rule) => `“${rule.pattern}”`).join(' or ');
  const destination =
    parent.domain_kind === 'domain' ? `the ${parent.domain_name} Data Domain` : parent.domain_name;
  const catalog =
    row.container.kind === 'catalog'
      ? row.container.name
      : row.container.parent_identity?.split('/').slice(-1)[0];
  const subject =
    row.container.kind === 'catalog'
      ? `Catalog “${row.container.name}”`
      : `Schema “${row.container.name}” in catalog “${catalog ?? 'its parent catalog'}”`;
  const lines = [
    `An administrator configured the source-level rule “${parent.name}” to include catalogs matching ${patterns} and assign them to ${destination}.`,
    `${subject} belongs to the “${group.name}” Filter Group because ${row.container.kind === 'catalog' ? 'its name' : 'its catalog name'} matches this rule.`,
  ];
  if (row.decision.platform_locked)
    lines.push(
      'A source-level exclusion configured by an administrator prevents scanning this item. Additional group filters cannot override that exclusion.',
    );
  else if (row.decision.conflict)
    lines.push(
      'The rules give conflicting results. An administrator must resolve them before this item can be scanned.',
    );
  else if (row.decision.pending)
    lines.push('An administrator still needs to confirm whether this item should be scanned.');
  else if (row.decision.group_rule_index != null)
    lines.push(
      row.decision.inherited_domain_suspended
        ? 'An additional filter excludes this item from scanning and suspends its inherited Data Domain. Explicit Asset assignments are retained.'
        : 'An additional filter in this Filter Group excludes this item from scanning. Its Data Domain assignment is retained.',
    );
  else if (row.decision.eligible)
    lines.push(
      group.active
        ? 'No additional group filter excludes this item. The source-level inclusion and assignment apply.'
        : 'Additional filters for this group are turned off. The source-level inclusion and assignment still apply.',
    );
  else lines.push('The published source rules currently exclude this item from scanning.');
  if (
    !row.decision.inherited_domain_suspended &&
    (row.decision.domain_kind !== parent.domain_kind ||
      (row.decision.domain_id ?? null) !== parent.domain_id)
  )
    lines.push(
      `A more specific source-level assignment places this item in ${row.decision.domain_kind === 'domain' ? props.domainName(row.decision.domain_id ?? null) : row.decision.domain_kind === 'enterprise_shared' ? 'Enterprise shared' : 'Unassigned'}.`,
    );
  return lines;
});
function inside(target: EventTarget | null) {
  // The floating explanation and its badge form one reading area.
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
}
function keepOpen() {
  // Moving from the badge into its explanation keeps the text available to read.
  clearTimeout(closeTimer);
}
function close(restoreFocus = false) {
  // Escape restores the reader's place without immediately reopening the explanation.
  keepOpen();
  panel.value?.hidePopover?.();
  open.value = false;
  pinned.value = false;
  if (restoreFocus) {
    restoringFocus = true;
    trigger.value?.focus();
    restoringFocus = false;
  }
}
function position() {
  // Reuse viewport-aware placement so compact rows and narrow tables never clip the explanation.
  if (!open.value || !panel.value || !trigger.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  if (anchor.bottom < 0 || anchor.top > innerHeight) return close();
  const styles = getComputedStyle(panel.value);
  const placed = anchoredPanel(
    anchor,
    panel.value.getBoundingClientRect().width,
    panel.value.scrollHeight,
    parseFloat(styles.getPropertyValue('--space-4')),
    parseFloat(styles.getPropertyValue('--space-2')),
    true,
  );
  Object.assign(panel.value.style, placed.style);
}
async function show() {
  // Hover, keyboard focus and tapping reveal the same published-scope explanation.
  if (restoringFocus) return;
  keepOpen();
  open.value = true;
  await nextTick();
  if (!open.value) return;
  panel.value?.showPopover?.();
  position();
}
function toggle() {
  // Clicking pins a hover explanation for touch users and longer reading.
  if (pinned.value) return close();
  pinned.value = true;
  void show();
}
function leave() {
  // Allow the pointer to cross the gap, while keyboard focus keeps the explanation open.
  keepOpen();
  closeTimer = setTimeout(() => {
    if (!pinned.value && !inside(document.activeElement)) close();
  }, 150);
}
function focusOut(event: FocusEvent) {
  // Leaving both the badge and text dismisses keyboard-open guidance.
  if (event.relatedTarget && !inside(event.relatedTarget)) close();
}
function outside(event: Event) {
  // Tapping elsewhere dismisses a pinned explanation.
  if (!inside(event.target)) close();
}
function escape(event: KeyboardEvent) {
  // Dismiss this explanation before a surrounding page consumes Escape.
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close(true);
  }
}
function stopListening() {
  // Closed or removed rows must not retain document-wide listeners.
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('scroll', position, true);
  window.removeEventListener('resize', position);
}
watch(open, (value) => {
  stopListening();
  if (!value) return;
  document.addEventListener('pointerdown', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('scroll', position, true);
  window.addEventListener('resize', position);
});
onBeforeUnmount(() => {
  keepOpen();
  stopListening();
});
</script>
<template>
  <button
    ref="trigger"
    type="button"
    class="mg-decision-trigger"
    :aria-label="`Explain ${state} status for ${row.container.name}`"
    :aria-expanded="open"
    :aria-describedby="open ? panelId : undefined"
    @pointerenter="show"
    @pointerleave="leave"
    @focus="show"
    @focusout="focusOut"
    @click="toggle"
  >
    <MarketplaceStatusBadge :label="label" :tone="tone" />
  </button>
  <Teleport to="body">
    <div
      v-if="open"
      :id="panelId"
      ref="panel"
      class="mg-decision-explanation"
      popover="manual"
      role="tooltip"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
    >
      <strong>{{ label }} · {{ row.container.name }}</strong>
      <p v-for="line in explanation" :key="line">{{ line }}</p>
    </div>
  </Teleport>
</template>
<style scoped>
.mg-decision-trigger {
  display: inline-flex;
  min-height: 0;
  align-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  font: inherit;
  cursor: help;
}
.mg-decision-explanation {
  position: fixed;
  z-index: var(--breadcrumb-menu-layer);
  inset: auto;
  box-sizing: border-box;
  width: min(var(--layout-sidebar-source), calc(100vw - var(--space-6)));
  overflow: auto;
  margin: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
.mg-decision-explanation p {
  margin: var(--space-2) 0 0;
}
</style>
