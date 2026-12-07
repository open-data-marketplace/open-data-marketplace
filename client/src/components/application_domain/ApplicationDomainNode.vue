<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Handle, Position, type NodeProps } from '@vue-flow/core';
import {
  ChevronDown,
  ChevronRight,
  ExternalLink,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import type {
  ApplicationDomainNodeAction,
  ApplicationDomainNodeData,
} from './applicationDomainNode';

const props = defineProps<NodeProps<ApplicationDomainNodeData>>();

const menuOpen = ref(false);
const menuTrigger = ref<HTMLButtonElement | null>(null);
const menuElement = ref<HTMLElement | null>(null);
const domain = computed(() => props.data.domain);
const ownerName = computed(() => props.data.ownerName);
const sourceSystemCount = computed(() => props.data.sourceSystemCount);
const selected = computed(() => props.data.selected);
const hasChildren = computed(() => props.data.hasChildren);
const expanded = computed(() => props.data.expanded);
const matchesSearch = computed(() => props.data.matchesSearch);
const canEdit = computed(() => props.data.canEdit);
const canAddChild = computed(() => props.data.canAddChild);
const deleting = computed(() => props.data.deleting);
const childLabel = computed(
  () => `${domain.value.name} has ${sourceSystemCount.value} associated source systems`,
);

function runAction(action: ApplicationDomainNodeAction) {
  menuOpen.value = false;
  props.data.onAction(action);
}

function closeMenu(restoreFocus = false) {
  menuOpen.value = false;
  if (restoreFocus) void nextTick(() => menuTrigger.value?.focus());
}

function handleMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault();
    closeMenu(true);
    return;
  }
  const items = [
    ...(menuElement.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []),
  ];
  const currentIndex = items.findIndex((item) => item === document.activeElement);
  const nextIndex =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : event.key === 'ArrowDown'
          ? (currentIndex + 1) % items.length
          : event.key === 'ArrowUp'
            ? (currentIndex - 1 + items.length) % items.length
            : -1;
  if (nextIndex >= 0) {
    event.preventDefault();
    items[nextIndex]?.focus();
  }
}

watch(menuOpen, async (open) => {
  if (!open) return;
  await nextTick();
  menuElement.value?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();
});
</script>

<template>
  <article
    class="application-domain-node"
    :class="{
      'application-domain-node--selected': selected,
      'application-domain-node--match': matchesSearch,
      'application-domain-node--menu-open': menuOpen,
    }"
  >
    <Handle type="target" :position="Position.Top" :connectable="false" />
    <Handle
      v-if="hasChildren && expanded"
      type="source"
      :position="Position.Bottom"
      :connectable="false"
    />
    <button
      class="application-domain-node__main"
      type="button"
      :aria-label="`${domain.name}. ${childLabel}. Owner: ${ownerName}.`"
      :aria-pressed="selected"
      @click="props.data.onSelect()"
    >
      <EntityIconBadge entity-type="application_domain" size="medium" />
      <span class="application-domain-node__copy">
        <strong :title="domain.name">{{ domain.name }}</strong>
        <span
          >{{ sourceSystemCount }}
          {{ sourceSystemCount === 1 ? 'source system' : 'source systems' }}</span
        >
      </span>
    </button>
    <button
      ref="menuTrigger"
      class="application-domain-node__menu-trigger"
      type="button"
      :aria-label="`Actions for ${domain.name}`"
      :aria-expanded="menuOpen"
      aria-haspopup="menu"
      @click.stop="menuOpen = !menuOpen"
      @keydown.esc.stop="closeMenu(true)"
    >
      <MoreHorizontal :size="18" aria-hidden="true" />
    </button>
    <div
      v-if="menuOpen"
      ref="menuElement"
      class="application-domain-node__menu"
      role="menu"
      @keydown="handleMenuKeydown"
      @click.stop
    >
      <button type="button" role="menuitem" @click="runAction('details')">
        <ExternalLink :size="16" aria-hidden="true" /> View details
      </button>
      <button v-if="canEdit" type="button" role="menuitem" @click="runAction('edit')">
        <Pencil :size="16" aria-hidden="true" /> Edit domain
      </button>
      <button v-if="canAddChild" type="button" role="menuitem" @click="runAction('add-child')">
        <Plus :size="16" aria-hidden="true" /> Add child domain
      </button>
      <button
        v-if="canEdit"
        type="button"
        role="menuitem"
        class="application-domain-node__delete"
        :disabled="deleting"
        @click="runAction('delete')"
      >
        <Trash2 :size="16" aria-hidden="true" /> Delete domain
      </button>
    </div>
    <button
      v-if="hasChildren"
      class="application-domain-node__toggle"
      type="button"
      :aria-label="`${expanded ? 'Collapse' : 'Expand'} ${domain.name} child domains and source systems`"
      :aria-expanded="expanded"
      @click.stop="props.data.onToggle()"
    >
      <ChevronDown v-if="expanded" :size="14" aria-hidden="true" />
      <ChevronRight v-else :size="14" aria-hidden="true" />
    </button>
  </article>
</template>

<style scoped>
.application-domain-node {
  position: relative;
  width: 300px;
  height: 108px;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  transition:
    border-color var(--motion) ease,
    background-color var(--motion) ease,
    box-shadow var(--motion) ease;
}
.application-domain-node:hover,
.application-domain-node--menu-open {
  border-color: var(--status-success);
  box-shadow: var(--shadow-xs);
}
.application-domain-node--selected {
  border-color: var(--status-success);
  background: var(--status-success-bg);
  box-shadow:
    inset 3px 0 var(--brand-orange),
    var(--shadow-xs);
}
.application-domain-node--match:not(.application-domain-node--selected) {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
.application-domain-node__main {
  display: flex;
  width: 100%;
  height: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-8) var(--space-3) var(--space-3);
  border: 0;
  border-radius: inherit;
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.application-domain-node__main:focus-visible,
.application-domain-node__menu-trigger:focus-visible,
.application-domain-node__toggle:focus-visible,
.application-domain-node__menu button:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
.application-domain-node__copy {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.application-domain-node__copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.application-domain-node__copy strong {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
}
.application-domain-node__menu-trigger {
  position: absolute;
  top: var(--space-2);
  right: var(--space-2);
  display: grid;
  width: 40px;
  height: 40px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.application-domain-node__menu-trigger:hover {
  background: var(--bg-subtle);
  color: var(--fg-primary);
}
.application-domain-node__menu {
  position: absolute;
  z-index: 10;
  top: var(--space-8);
  right: var(--space-2);
  display: grid;
  min-width: 190px;
  padding: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-md);
}
.application-domain-node__menu button {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.application-domain-node__menu button:hover {
  background: var(--bg-subtle);
}
.application-domain-node__menu button:disabled {
  /* Disabled labels remain readable on their supporting surface. */
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.application-domain-node__menu .application-domain-node__delete {
  color: var(--status-danger);
}
.application-domain-node__toggle {
  position: absolute;
  z-index: 2;
  bottom: -19px;
  left: calc(50% - 20px);
  display: grid;
  width: 40px;
  height: 40px;
  min-height: 0;
  place-items: center;
  padding: 0;
  border: 1px solid var(--status-success);
  border-radius: 50%;
  background: var(--bg-surface);
  color: var(--status-success);
  cursor: pointer;
}
</style>
