<script setup lang="ts">
import { Handle, Position, type NodeProps } from '@vue-flow/core';
import ExplorerCard from './ExplorerCard.vue';
import type { ExplorerNodeData } from './explorerGraph';
// Physical paths enter from above; registered consumption links Product and Use Case cards sideways.
defineProps<NodeProps<ExplorerNodeData>>();
</script>
<template>
  <div :class="{ 'explorer-dimmed': data.dimmed }">
    <Handle
      type="target"
      :position="
        !data.vertical && (data.node.lane === 'use_case' || data.node.lane === 'product')
          ? Position.Left
          : Position.Top
      "
      :connectable="false"
    />
    <ExplorerCard
      :node="data.node"
      :selected="selected"
      :note="data.note"
      :highlighted="data.highlighted"
      @select="data.select"
    />
    <Handle
      type="source"
      :position="!data.vertical && data.node.lane === 'product' ? Position.Right : Position.Bottom"
      :connectable="false"
    />
  </div>
</template>
