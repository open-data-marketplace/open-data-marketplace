<script setup lang="ts">
import MarketplaceFilterPanel from '../../shared/MarketplaceFilterPanel.vue';
import type { DirectionFilter } from './graphModel';

defineProps<{
  direction: DirectionFilter;
  types: Array<{ id: number; label: string; count: number }>;
  hiddenTypeIds: ReadonlySet<number>;
  glossaries: Array<{ id: number; label: string; count: number }>;
  hiddenGlossaryIds: ReadonlySet<number>;
  search: string;
  matchCount: number;
}>();
const emit = defineEmits<{
  'update:direction': [value: DirectionFilter];
  'update:search': [value: string];
  'toggle-type': [typeId: number];
  'toggle-glossary': [glossaryId: number];
  reset: [];
}>();
</script>

<template>
  <!-- Graph refinement stays beside its canvas and legend, including on narrow screens. -->
  <MarketplaceFilterPanel
    class="graph-side-card"
    heading-id="graph-filter-title"
    aria-labelledby="graph-filter-title"
    :disclosure="false"
    @clear="emit('reset')"
  >
    <template #search
      ><div class="marketplace-filter-panel__field">
        <label class="graph-field" for="graph-find-term">Find a term in the graph</label>
        <div class="marketplace-filter-panel__search-control">
          <input
            id="graph-find-term"
            type="search"
            :value="search"
            @input="emit('update:search', ($event.target as HTMLInputElement).value)"
          />
        </div>
      </div>
      <p v-if="search" class="graph-hint" role="status">
        {{ matchCount }} matching {{ matchCount === 1 ? 'term' : 'terms' }}
      </p>
    </template>
    <div class="marketplace-filter-panel__field">
      <label for="graph-direction">Direction</label>
      <select
        id="graph-direction"
        :value="direction"
        @change="
          emit('update:direction', ($event.target as HTMLSelectElement).value as DirectionFilter)
        "
      >
        <option value="both">Incoming and outgoing</option>
        <option value="outgoing">Outgoing only</option>
        <option value="incoming">Incoming only</option>
      </select>
    </div>

    <fieldset class="graph-types">
      <legend>Relationship types</legend>
      <p v-if="!types.length" class="graph-hint">No relationship types loaded.</p>
      <label class="marketplace-filter-panel__option" v-for="type in types" :key="type.id">
        <input
          type="checkbox"
          :checked="!hiddenTypeIds.has(type.id)"
          @change="emit('toggle-type', type.id)"
        />
        <span
          >{{ type.label }} <span class="graph-hint">({{ type.count }})</span></span
        >
      </label>
    </fieldset>
    <fieldset class="graph-types graph-glossaries">
      <legend>Glossaries</legend>
      <p v-if="!glossaries.length" class="graph-hint">No connected glossaries loaded.</p>
      <label
        class="marketplace-filter-panel__option"
        v-for="glossary in glossaries"
        :key="glossary.id"
      >
        <input
          type="checkbox"
          :checked="!hiddenGlossaryIds.has(glossary.id)"
          @change="emit('toggle-glossary', glossary.id)"
        />
        <span
          >{{ glossary.label }} <span class="graph-hint">({{ glossary.count }})</span></span
        >
      </label>
    </fieldset>
  </MarketplaceFilterPanel>
</template>

<style scoped>
/* Graph-specific filter controls share the existing filter panel frame. */
.graph-types {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
  display: grid;
  gap: var(--space-2);
}
.graph-types legend {
  margin-bottom: var(--space-2);
  padding: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.graph-hint {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>
