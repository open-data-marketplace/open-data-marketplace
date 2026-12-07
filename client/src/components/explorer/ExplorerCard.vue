<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import type { ExplorerNode } from '../../services/dataExplorer';
import { kindLabel } from './explorerGraph';
import ExplorerBusinessBadge from './ExplorerBusinessBadge.vue';
// Identical cards are measured before layout and used for keyboard and pointer selection.
defineProps<{
  node: ExplorerNode;
  selected?: boolean;
  measuring?: boolean;
  note?: string;
  highlighted?: boolean;
}>();
defineEmits<{ select: [] }>();
</script>
<template>
  <div
    class="explorer-card-container"
    :class="{ 'explorer-card-container--business': node.collection, 'is-highlighted': highlighted }"
  >
    <button
      type="button"
      class="explorer-card"
      :class="[
        `explorer-tone--${node.lane}`,
        { 'is-selected': selected, 'is-imported': node.is_imported },
      ]"
      :tabindex="measuring ? -1 : 0"
      :aria-pressed="selected"
      @click="$emit('select')"
    >
      <EntityIcon
        :entity-type="
          node.lane === 'use_case'
            ? 'use_case'
            : node.lane === 'physical'
              ? 'data_asset'
              : node.lane === 'product'
                ? 'data_product'
                : node.kind === 'business_attribute'
                  ? 'business_attribute'
                  : node.kind === 'business_object'
                    ? 'business_object'
                    : node.kind === 'logical_attribute'
                      ? 'logical_attribute'
                      : 'logical_entity'
        "
        :asset-type="node.lane === 'physical' ? node.kind : undefined"
        size="lg"
      />
      <span class="explorer-card__copy"
        ><span class="explorer-card__kind">{{ kindLabel(node) }}</span>
        <strong :title="node.name">{{ node.name }}</strong>
        <span
          class="explorer-card__context"
          :title="node.context ?? node.parent ?? node.source_system ?? ''"
          >{{
            node.lane === 'product'
              ? `${node.version} · ${node.status}`
              : node.lane === 'use_case'
                ? `${node.status} · ${node.domain}`
                : node.lane === 'logical' && node.parent
                  ? `${node.parent} · ${node.context}`
                  : (node.context ?? node.parent ?? node.source_system)
          }}</span
        >
        <span v-if="node.lane === 'business' && node.domain" class="explorer-card__context">{{
          node.domain
        }}</span>
        <span v-if="node.archived" class="explorer-card__note">Archived</span>
        <span v-if="note" class="explorer-card__note">{{ note }}</span>
      </span>
    </button>
    <span v-if="node.collection && !measuring" class="explorer-card__badge nodrag nopan">
      <ExplorerBusinessBadge :node="node" />
    </span>
    <span v-else-if="node.collection" class="explorer-card__badge" aria-hidden="true">{{
      node.is_imported ? 'Imported' : 'Authoritative'
    }}</span>
  </div>
</template>
<style scoped>
.explorer-card {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 238px;
  min-height: 84px;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--explorer-color);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.explorer-card-container {
  position: relative;
  width: max-content;
}
.explorer-card-container--business .explorer-card {
  width: 280px;
  min-height: 100px;
}
.explorer-card-container--business .explorer-card__kind {
  padding-right: var(--space-9);
}
.explorer-card__badge {
  position: absolute;
  top: var(--space-1);
  right: var(--space-2);
  font-size: var(--font-size-badge);
}
.explorer-card__note {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.is-highlighted .explorer-card {
  border-width: var(--focus-width);
}
.explorer-card > .entity-icon {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
  color: var(--explorer-color);
}
.explorer-card__copy {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
}
.explorer-card__kind {
  color: var(--explorer-color);
  font-size: var(--font-size-badge);
}
.explorer-card strong {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  font-size: var(--font-size-small);
  line-height: var(--line-height-heading);
}
.explorer-card__context {
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.explorer-card:hover {
  background: var(--explorer-background);
}
.explorer-card.is-imported {
  background: color-mix(in srgb, var(--explorer-background) 35%, var(--bg-surface));
}
.explorer-card:focus-visible,
.explorer-card.is-selected {
  outline: var(--focus-width) solid var(--explorer-color);
  outline-offset: var(--focus-offset);
}
</style>
