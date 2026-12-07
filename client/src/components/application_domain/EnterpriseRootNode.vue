<script setup lang="ts">
import { Handle, Position, type NodeProps } from '@vue-flow/core';
import { ChevronDown, ChevronRight } from '@lucide/vue';
import { branding, assetUrl } from '../../services/branding';

defineProps<NodeProps<{ expanded: boolean; onToggle: () => void }>>();
</script>
<template>
  <article class="enterprise-root-node">
    <span class="enterprise-root-node__logo">
      <img :src="assetUrl(branding.logo, 'logo')" :alt="branding.logo_alt" />
    </span>
    <div>
      <strong>{{ branding.organization_name }}</strong
      ><span>Root application domain</span>
    </div>
    <button
      class="nodrag nopan"
      type="button"
      :aria-expanded="data.expanded"
      :aria-label="`${data.expanded ? 'Collapse' : 'Expand'} ${branding.organization_name} hierarchy`"
      @click="data.onToggle"
    >
      <ChevronDown v-if="data.expanded" :size="16" /><ChevronRight v-else :size="16" />
    </button>
    <Handle type="source" :position="Position.Bottom" :connectable="false" />
  </article>
</template>
<style scoped>
.enterprise-root-node {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 300px;
  height: 108px;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.enterprise-root-node__logo {
  display: grid;
  place-items: center;
  width: var(--space-8);
  height: var(--space-8);
  padding: var(--space-2);
  border-radius: var(--radius-card);
  background: var(--bg-brand-subtle, var(--bg-subtle));
}
.enterprise-root-node__logo img,
.enterprise-root-node__logo svg {
  width: 100%;
  height: 100%;
}
.enterprise-root-node div {
  display: grid;
  gap: var(--space-1);
}
.enterprise-root-node strong {
  color: var(--fg-heading);
  font-size: var(--font-size-control);
}
.enterprise-root-node span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.enterprise-root-node button {
  display: grid;
  place-items: center;
  margin-left: auto;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.enterprise-root-node button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
</style>
