<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Handle, Position, type NodeProps } from '@vue-flow/core';
import { KeyRound } from '@lucide/vue';
import EntityIcon from '../shared/EntityIcon.vue';
import type { DiagramNodeData } from './logicalDiagramGraph';

const props = defineProps<NodeProps<DiagramNodeData>>();
const card = ref<HTMLElement | null>(null);
let observer: ResizeObserver | undefined;

function measure() {
  const element = card.value;
  if (!element) return;
  const ports = props.data.ports.map((port) => {
    const row = [...element.querySelectorAll<HTMLElement>('[data-attribute-handle]')].find(
      (item) => item.dataset.attributeHandle === port.semanticId,
    );
    return {
      ...port,
      x: port.side === 'right' ? element.offsetWidth : 0,
      y: row ? row.offsetTop + row.offsetHeight / 2 : element.offsetHeight / 2,
    };
  });
  props.data.measure?.(props.id, {
    width: element.offsetWidth,
    height: element.offsetHeight,
    ports,
  });
}
onMounted(() => {
  // Port positions are measured in unscaled card coordinates, including real font metrics.
  observer = new ResizeObserver(measure);
  if (card.value) observer.observe(card.value);
  void nextTick(measure);
});
watch(
  () => props.data.ports,
  () => void nextTick(measure),
);
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <article
    ref="card"
    class="logical-entity-node"
    :class="{ 'is-selected': selected, 'is-external': data.external }"
    :aria-label="`${data.entity.name}, ${data.entity.attributes.length} attributes`"
  >
    <header class="logical-entity-node__header">
      <EntityIcon entity-type="logical_entity" size="sm" />
      <strong :title="data.entity.name">{{ data.entity.name }}</strong>
      <span>{{ data.entity.attributes.length }} attributes</span>
    </header>
    <p
      v-if="data.external"
      class="logical-entity-node__model"
      :title="data.entity.logical_data_model_name"
    >
      External · {{ data.entity.logical_data_model_name }}
    </p>
    <div
      v-for="attribute in data.entity.attributes"
      :key="attribute.id"
      class="logical-entity-node__row"
      :class="{ 'is-highlighted': data.highlightedHandles.includes(attribute.handle_id) }"
      :data-attribute-handle="attribute.handle_id"
    >
      <span class="logical-entity-node__identifiers">
        <KeyRound v-if="attribute.is_primary_identifier" :size="12" aria-hidden="true" />
        <span
          v-if="attribute.is_primary_identifier"
          class="logical-identifier"
          title="Primary identifier"
          >PK<span class="sr-only"> — Primary identifier</span></span
        >
        <span
          v-if="attribute.is_foreign_identifier"
          class="logical-identifier"
          title="Foreign identifier"
          >FK<span class="sr-only"> — Foreign identifier</span></span
        >
      </span>
      <span
        class="logical-entity-node__name"
        :class="{
          'is-identifier': attribute.is_primary_identifier || attribute.is_foreign_identifier,
        }"
        :title="attribute.name"
        >{{ attribute.name }}</span
      >
      <span class="logical-entity-node__type" :title="attribute.display_type ?? undefined">{{
        attribute.display_type ?? '—'
      }}</span>
      <Handle
        v-for="port in data.ports.filter((item) => item.semanticId === attribute.handle_id)"
        :id="port.id"
        :key="port.id"
        :type="port.role"
        :position="port.side === 'right' ? Position.Right : Position.Left"
        :connectable="false"
        :class="{ 'is-highlighted': data.highlightedHandles.includes(attribute.handle_id) }"
      />
    </div>
    <p v-if="!data.entity.attributes.length" class="logical-entity-node__empty">
      No published attributes
    </p>
    <Handle
      v-for="port in data.ports.filter((item) => item.semanticId === null)"
      :id="port.id"
      :key="port.id"
      :type="port.role"
      :position="port.side === 'right' ? Position.Right : Position.Left"
      :connectable="false"
      class="logical-entity-node__entity-handle"
    />
  </article>
</template>

<style scoped>
.logical-entity-node {
  position: relative;
  width: calc(var(--space-9) * 4 + var(--space-2));
  border: 1px solid var(--entity-logical-data-model-color);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
  font-size: var(--font-size-caption);
}
.logical-entity-node.is-selected {
  border-color: var(--entity-logical-data-model-color);
  box-shadow: 0 0 0 1px var(--entity-logical-data-model-color);
}
.logical-entity-node.is-external {
  border-style: dashed;
}
.logical-entity-node__header {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--entity-logical-data-model-color);
  border-radius: var(--radius-md) var(--radius-md) 0 0;
  background: var(--entity-logical-data-model-background);
}
.logical-entity-node__header strong {
  flex: 1;
  min-width: 0;
  font-size: var(--font-size-small);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.logical-entity-node__header > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  white-space: nowrap;
}
.logical-entity-node__row {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-height: calc(var(--space-5) + var(--space-1));
  padding-inline: var(--space-2);
  border-bottom: 1px solid var(--border-default);
}
.logical-entity-node__row:last-of-type {
  border-bottom: 0;
}
.logical-entity-node__row.is-highlighted {
  background: var(--entity-logical-data-model-background);
}
.logical-entity-node__identifiers {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-1);
  flex: 0 0 calc(var(--space-9) - var(--space-1));
  color: var(--entity-logical-data-model-color);
}
.logical-entity-node__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.logical-entity-node__name.is-identifier {
  font-weight: 600;
}
.logical-entity-node__type {
  max-width: calc(var(--space-10) + var(--space-2));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.logical-entity-node__model,
.logical-entity-node__empty {
  padding: var(--space-2) var(--space-3);
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  overflow-wrap: anywhere;
}
.logical-entity-node :deep(.vue-flow__handle) {
  width: var(--space-2);
  height: var(--space-2);
  min-width: 0;
  min-height: 0;
  border: 1px solid var(--entity-logical-data-model-color);
  background: var(--bg-surface);
  pointer-events: none;
}
.logical-entity-node :deep(.vue-flow__handle.is-highlighted) {
  background: var(--entity-logical-data-model-color);
}
.logical-entity-node__entity-handle {
  border-radius: 0;
}
</style>
