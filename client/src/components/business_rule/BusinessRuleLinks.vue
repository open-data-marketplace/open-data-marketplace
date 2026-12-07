<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue';
import { CircleCheck, Tag } from '@lucide/vue';
import {
  getBusinessRule,
  type BusinessRuleDetail,
  type BusinessRuleListItem,
  type RuleLinkKind,
} from '../../services/businessRules';
import { ENTITY_VISUALS } from '../shared/entityVisuals';

const props = defineProps<{ rule: BusinessRuleListItem }>();
// Each badge previews only its own explicit relationships; attribute parents are context, not links.
const badges = computed(() => [
  {
    kind: 'entities' as const,
    label: 'Logical Entities',
    count: props.rule.logical_entity_count,
    singular: 'entity',
    icon: ENTITY_VISUALS.logical_data_model.component,
  },
  {
    kind: 'attributes' as const,
    label: 'Logical Attributes',
    count: props.rule.logical_attribute_count,
    singular: 'attribute',
    icon: Tag,
  },
  {
    kind: 'checks' as const,
    label: 'Data Quality Checks',
    count: props.rule.data_quality_check_count,
    singular: 'check',
    icon: CircleCheck,
  },
]);
const selected = ref<RuleLinkKind | null>(null);
const trigger = ref<HTMLElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const detail = ref<BusinessRuleDetail | null>(null);
const loading = ref(false);
const error = ref(false);
let pending: Promise<void> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
const panelId = `business-rule-links-${props.rule.id}`;
const title = computed(() => badges.value.find((badge) => badge.kind === selected.value)?.label);
const items = computed(() => {
  // Names remain separate from their model, entity or Asset context for quick scanning.
  if (!detail.value) return [];
  if (selected.value === 'entities')
    return detail.value.logical_entities.map((item) => ({
      id: item.id,
      name: item.name,
      context: item.logical_data_model_name,
    }));
  if (selected.value === 'attributes')
    return detail.value.logical_attributes.map((item) => ({
      id: item.id,
      name: item.name,
      context: [item.logical_data_model_name, item.logical_entity_name].filter(Boolean).join(' · '),
    }));
  return detail.value.data_quality_checks.map((item) => ({
    id: item.id,
    name: item.name,
    context: [item.source_system_name, item.asset_name].filter(Boolean).join(' · '),
  }));
});

function keepOpen() {
  // Let people move from a badge into its scrollable preview without dismissing it.
  clearTimeout(closeTimer);
}
function close() {
  // Close the floating preview when its row or surrounding viewport changes.
  keepOpen();
  panel.value?.hidePopover?.();
  selected.value = null;
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', close);
  document.removeEventListener('scroll', scroll, true);
}
function inside(target: EventTarget | null) {
  // The panel is teleported outside the table, but still belongs to the badge interaction.
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
}
function outside(event: Event) {
  // Tapping elsewhere dismisses touch and keyboard previews.
  if (!inside(event.target)) close();
}
function escape(event: KeyboardEvent) {
  // Escape dismisses a preview while preserving the reader's place in the table.
  if (event.key === 'Escape') {
    const restoreFocus = panel.value?.contains(document.activeElement);
    close();
    if (restoreFocus) {
      trigger.value?.focus();
      close();
    }
  }
}
function scroll(event: Event) {
  // Follow the badge when its table scrolls, while leaving list scrolling undisturbed.
  if (event.target instanceof Node && !panel.value?.contains(event.target)) void position();
}
function leave() {
  // A short bridge makes the gap between the badge and floating panel traversable.
  keepOpen();
  closeTimer = setTimeout(() => {
    if (!inside(document.activeElement)) close();
  }, 150);
}
function focusOut(event: FocusEvent) {
  // Keyboard navigation closes the preview once focus leaves both surfaces.
  if (event.relatedTarget && !inside(event.relatedTarget)) close();
}
function tabInto(event: KeyboardEvent) {
  // Make the scrollable list and its retry action reachable directly from the badge.
  if (selected.value && !event.shiftKey) {
    event.preventDefault();
    panel.value?.focus();
  }
}
async function position() {
  // Fit the compact preview inside the viewport and flip above rows near the bottom.
  await nextTick();
  const element = panel.value;
  const anchor = trigger.value?.getBoundingClientRect();
  if (!element || !anchor || !selected.value) return;
  if (
    anchor.bottom <= 0 ||
    anchor.top >= window.innerHeight ||
    anchor.right <= 0 ||
    anchor.left >= window.innerWidth
  ) {
    close();
    return;
  }
  element.showPopover?.();
  const spacing = getComputedStyle(document.documentElement);
  const gap = Number.parseFloat(spacing.getPropertyValue('--space-2')) || 0;
  const margin = Number.parseFloat(spacing.getPropertyValue('--space-4')) || 0;
  const below = window.innerHeight - anchor.bottom - margin - gap;
  const above = anchor.top - margin - gap;
  const up = below < element.scrollHeight && above > below;
  element.style.maxHeight = `${Math.max(0, up ? above : below)}px`;
  const box = element.getBoundingClientRect();
  element.style.left = `${Math.max(margin, Math.min(anchor.right - box.width, window.innerWidth - box.width - margin))}px`;
  element.style.top = `${up ? anchor.top - box.height - gap : anchor.bottom + gap}px`;
}
async function load() {
  // Fetch once on demand per row, sharing the result across all three badge previews.
  if (detail.value) return;
  if (pending) return pending;
  loading.value = true;
  error.value = false;
  pending = getBusinessRule(props.rule.id)
    .then((value) => {
      if (!disposed) detail.value = value;
    })
    .catch(() => {
      if (!disposed) error.value = true;
    })
    .finally(() => {
      loading.value = false;
      pending = undefined;
      if (!disposed) void position();
    });
  return pending;
}
function open(kind: RuleLinkKind, event: Event) {
  // Zero-count badges never initiate a request or create a popover.
  if (!badges.value.some((badge) => badge.kind === kind && badge.count > 0)) return;
  keepOpen();
  selected.value = kind;
  trigger.value = event.currentTarget as HTMLElement;
  document.addEventListener('pointerdown', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', close);
  document.addEventListener('scroll', scroll, true);
  void load();
  void position();
}
onBeforeUnmount(() => {
  // Leaving the page releases the preview and ignores any late relationship response.
  disposed = true;
  close();
});
</script>

<template>
  <div class="business-rules__links">
    <component
      :is="badge.count ? 'button' : 'span'"
      v-for="badge in badges"
      :key="badge.kind"
      :type="badge.count ? 'button' : undefined"
      :aria-label="`${badge.count} linked ${badge.label}`"
      :class="{ 'is-zero': !badge.count }"
      :aria-expanded="badge.count ? selected === badge.kind : undefined"
      :aria-controls="badge.count && selected === badge.kind ? panelId : undefined"
      :aria-haspopup="badge.count ? 'dialog' : undefined"
      @mouseenter="open(badge.kind, $event)"
      @mouseleave="leave"
      @focus="open(badge.kind, $event)"
      @focusout="focusOut"
      @click="open(badge.kind, $event)"
      @keydown.tab="tabInto"
    >
      <component :is="badge.icon" aria-hidden="true" />{{ badge.count }}
      {{ badge.count === 1 ? badge.singular : badge.kind }}
    </component>
  </div>
  <Teleport to="body">
    <section
      v-if="selected"
      :id="panelId"
      ref="panel"
      popover="manual"
      role="dialog"
      tabindex="-1"
      :aria-label="`${title} linked to ${rule.name}`"
      class="business-rule-popover"
      @mouseenter="keepOpen"
      @mouseleave="leave"
      @focusout="focusOut"
    >
      <div class="popover__body">
        <h3>{{ title }}</h3>
        <p v-if="loading" role="status">Loading linked items…</p>
        <div v-else-if="error" role="alert">
          <p>Linked items could not be loaded.</p>
          <button type="button" @click="load">Retry</button>
        </div>
        <ul v-else-if="items.length">
          <li v-for="item in items" :key="item.id">
            <strong>{{ item.name }}</strong>
            <span v-if="item.context">{{ item.context }}</span>
          </li>
        </ul>
        <p v-else>No linked items available.</p>
      </div>
    </section>
  </Teleport>
</template>

<style scoped>
/* Preserve the catalogue's compact badges while making populated counts discoverable controls. */
.business-rules__links {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.business-rules__links > :is(span, button) {
  display: inline-flex;
  min-height: 0;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-md);
  background: var(--entity-business-rule-background);
  color: var(--entity-business-rule-color);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  line-height: inherit;
  white-space: nowrap;
}
.business-rules__links > button {
  cursor: pointer;
}
.business-rules__links > button:hover,
.business-rules__links > button[aria-expanded='true'] {
  border-color: currentcolor;
}
.business-rules__links svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  flex-shrink: 0;
}
.business-rules__links .is-zero {
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
}
/* The native top layer keeps previews visible outside the horizontally scrolling table. */
.business-rule-popover {
  position: fixed;
  inset: auto;
  width: min(var(--layout-sidebar-compact), calc(100vw - var(--space-7)));
  margin: 0;
  padding: 0;
  overflow: auto;
  overscroll-behavior: contain;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--typeahead-shadow);
  font-size: var(--font-size-caption);
}
.popover__body {
  padding: var(--space-4);
}
.popover__body h3 {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-body);
}
.popover__body p {
  margin: 0;
}
.popover__body ul {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}
.popover__body li {
  display: grid;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.popover__body li span {
  color: var(--fg-secondary);
}
</style>
