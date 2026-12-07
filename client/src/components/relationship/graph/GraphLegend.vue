<script setup lang="ts">
import { entityVisualTokens } from '../../shared/entityVisuals';
defineProps<{ mode: 'glossary_model' | 'term_neighborhood' }>();
// The legend uses the exact palette applied to the graph in either appearance.
const conceptSwatches = [
  { key: 'term', label: 'Business Terms', palette: entityVisualTokens('business_term') },
  {
    key: 'layer',
    label: 'Business Objects and Attributes',
    palette: entityVisualTokens('business_layer'),
  },
];
const states = [
  { glyph: '+', label: 'More relationships available', tone: 'more' },
  { glyph: '✓', label: 'All available relationships loaded', tone: 'complete' },
  { glyph: '…', label: 'Loading relationships', tone: 'loading' },
  { glyph: '!', label: 'Could not load relationships', tone: 'failed' },
];
</script>

<template>
  <section class="graph-side-card" aria-labelledby="graph-legend-title">
    <h2 id="graph-legend-title">Legend</h2>
    <ul class="graph-legend">
      <li v-if="mode === 'term_neighborhood'">
        <span class="graph-legend__swatch graph-legend__swatch--root" aria-hidden="true" />Current
        concept
      </li>
      <li v-for="swatch in conceptSwatches" :key="swatch.key">
        <span
          class="graph-legend__swatch"
          :class="`graph-legend__swatch--${swatch.key}`"
          :style="{ backgroundColor: swatch.palette.background, borderColor: swatch.palette.color }"
          aria-hidden="true"
        />{{ swatch.label }}
      </li>
      <li v-if="mode === 'glossary_model'">
        <span
          class="graph-legend__swatch graph-legend__swatch--external"
          aria-hidden="true"
        />External context term (dashed border)
      </li>
      <li>
        <span class="graph-legend__line graph-legend__line--critical" aria-hidden="true">→</span
        >Critical relationship
      </li>
      <li><span class="graph-legend__line" aria-hidden="true">→</span>Relationship direction</li>
      <li v-for="state in states" :key="state.tone">
        <span
          class="graph-legend__badge"
          :class="`graph-legend__badge--${state.tone}`"
          aria-hidden="true"
          >{{ state.glyph }}</span
        >{{ state.label }}
      </li>
    </ul>
  </section>
</template>

<style scoped>
.graph-side-card {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.graph-side-card h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
}
.graph-legend {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.graph-legend li {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.graph-legend__swatch {
  width: 22px;
  height: 14px;
  flex: none;
  border: var(--border-width) solid var(--fg-secondary);
  border-radius: 3px;
  background: var(--bg-subtle);
}
.graph-legend__swatch--root {
  border-width: var(--focus-width);
  box-shadow: var(--shadow-xs);
}
.graph-legend__swatch--external {
  border-style: dashed;
  border-color: var(--fg-secondary);
}
.graph-legend__line {
  width: 22px;
  flex: none;
  text-align: center;
  color: var(--fg-secondary);
}
.graph-legend__line--critical {
  color: var(--status-danger);
}
.graph-legend__badge {
  display: inline-grid;
  width: 20px;
  height: 20px;
  flex: none;
  place-items: center;
  border-radius: 50%;
  color: var(--bg-surface);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.graph-legend__badge--more {
  background: var(--link-color);
}
.graph-legend__badge--complete {
  background: var(--status-success);
}
.graph-legend__badge--loading {
  background: var(--fg-secondary);
}
.graph-legend__badge--failed {
  background: var(--status-danger);
}
</style>
