<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import type { LineageNode } from '../../services/generated/lineage_node';
import { LINEAGE_CANVAS_LAYOUT } from './lineageCanvasLayout';
import AssetTypeIcon from './AssetTypeIcon.vue';

const props = defineProps<{
  asset: LineageNode;
  focused: boolean;
  inspected: boolean;
  dimmed: boolean;
}>();

const catalogName = computed(
  () => props.asset.catalog?.display_name || props.asset.catalog?.name || '',
);
const parentContext = computed(() =>
  [props.asset.schema, props.asset.asset_type.code === 'column' ? props.asset.table : null]
    .filter((item) => item !== null)
    .map((item) => item?.display_name || item?.name)
    .join(' · '),
);
</script>

<template>
  <article
    class="lineage-asset-card"
    :data-asset-id="asset.id"
    :style="{ width: `${LINEAGE_CANVAS_LAYOUT.nodeWidth}px` }"
    :class="{
      'lineage-asset-card--focused': focused,
      'lineage-asset-card--inspected': inspected,
      'lineage-asset-card--dimmed': dimmed,
      'lineage-asset-card--inactive': asset.status !== 'active',
      'lineage-asset-card--column': asset.asset_type.code === 'column',
    }"
    :title="asset.external_qualified_name || asset.name"
  >
    <Handle type="target" :position="Position.Left" :connectable="false" />
    <div class="lineage-asset-card__topline">
      <AssetTypeIcon :code="asset.asset_type.code" class="lineage-asset-card__icon" />
      <div class="lineage-asset-card__source-context">
        <span
          v-if="asset.source_system"
          class="lineage-asset-card__source"
          :title="asset.source_system.name"
        >
          {{ asset.source_system.name }}
        </span>
        <span v-if="catalogName" class="lineage-asset-card__catalog" :title="catalogName">
          {{ catalogName }}
        </span>
      </div>
    </div>

    <div v-if="parentContext" class="lineage-asset-card__context" :title="parentContext">
      {{ parentContext }}
    </div>
    <h3 class="lineage-asset-card__name" :title="asset.name">{{ asset.name }}</h3>

    <div class="lineage-asset-card__footer">
      <span class="lineage-asset-card__type">{{ asset.asset_type.name }}</span>
      <span v-if="asset.distance > 0" class="lineage-asset-card__distance">
        {{ asset.distance }} {{ asset.distance === 1 ? 'hop' : 'hops' }}
      </span>
      <span v-else-if="focused" class="lineage-asset-card__focus-label">Starting asset</span>
    </div>
    <Handle type="source" :position="Position.Right" :connectable="false" />
  </article>
</template>

<style scoped>
.lineage-asset-card {
  position: relative;
  display: grid;
  min-height: 108px;
  align-content: start;
  gap: var(--space-1);
  padding: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  transition:
    opacity var(--motion) ease,
    border-color var(--motion) ease,
    box-shadow var(--motion) ease;
}
.lineage-asset-card :deep(.vue-flow__handle) {
  pointer-events: none;
  opacity: 0;
}
.lineage-asset-card--focused {
  border: 1px solid var(--status-success);
  /* The focal asset is a graph role, independent of generic interaction branding. */
  background: var(--status-neutral-bg);
}
:root[data-theme='dark'] .lineage-asset-card--focused {
  border-color: var(--status-success);
}
.lineage-asset-card--inspected:not(.lineage-asset-card--focused) {
  border-color: var(--link-color);
  box-shadow: 0 0 0 3px var(--focus-ring-soft);
}
.lineage-asset-card--inactive {
  border-style: dashed;
}
.lineage-asset-card--dimmed {
  opacity: 0.38;
}
.lineage-asset-card__topline,
.lineage-asset-card__footer {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.lineage-asset-card__topline {
  min-height: 32px;
}
.lineage-asset-card__icon {
  width: 32px;
  height: 32px;
  border-radius: var(--radius-md);
}
.lineage-asset-card__icon :deep(svg) {
  width: 18px;
  height: 18px;
}
.lineage-asset-card__source-context {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.lineage-asset-card__source,
.lineage-asset-card__catalog,
.lineage-asset-card__context,
.lineage-asset-card__type,
.lineage-asset-card__distance,
.lineage-asset-card__focus-label {
  font-size: var(--font-size-caption);
}
.lineage-asset-card__source,
.lineage-asset-card__catalog {
  overflow: hidden;
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lineage-asset-card__catalog {
  color: var(--fg-muted);
  font-weight: 400;
}
.lineage-asset-card__context {
  overflow: hidden;
  color: var(--fg-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lineage-asset-card__name {
  overflow: hidden;
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-body);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lineage-asset-card__footer {
  justify-content: space-between;
  margin-top: var(--space-1);
}
.lineage-asset-card__type {
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
}
.lineage-asset-card__distance,
.lineage-asset-card__focus-label {
  color: var(--fg-muted);
}
</style>
