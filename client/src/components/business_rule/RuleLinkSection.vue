<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import type { BusinessRuleLookupItem, RuleLinkKind } from '../../services/businessRules';
defineProps<{
  kind: RuleLinkKind;
  title: string;
  action: string;
  items: BusinessRuleLookupItem[];
  disabled?: boolean;
  readOnly?: boolean;
}>();
const emit = defineEmits<{ add: []; remove: [id: number] }>();
</script>
<template>
  <!-- Each applicability/evidence collection is independent; removal only changes this draft. -->
  <section class="rule-links" :aria-label="title">
    <header>
      <h3>{{ title }} ({{ items.length }})</h3>
      <button
        v-if="!readOnly"
        type="button"
        class="button button-secondary"
        :disabled="disabled"
        @click="emit('add')"
      >
        + {{ action }}
      </button>
    </header>
    <p v-if="!items.length">None selected.</p>
    <ul v-else>
      <li v-for="item in items" :key="item.id">
        <EntityIcon
          :entity-type="kind === 'checks' ? 'data_quality' : 'logical_data_model'"
          size="sm"
          variant="soft"
          style="
            color: var(--entity-business-rule-color);
            --entity-icon-background-override: var(--entity-business-rule-background);
          "
        />
        <strong>{{ item.name }}</strong
        ><span class="rule-links__context">{{ item.context }}</span>
        <button
          v-if="!readOnly"
          type="button"
          :aria-label="`Remove ${item.name}`"
          :disabled="disabled"
          @click="emit('remove', item.id)"
        >
          ×
        </button>
      </li>
    </ul>
  </section>
</template>
<style scoped>
.rule-links {
  margin-top: var(--space-4);
}
.rule-links header {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  justify-content: space-between;
  flex-wrap: wrap;
}
.rule-links h3,
.rule-links p {
  margin: 0;
  font-size: var(--font-size-small);
}
.rule-links ul {
  list-style: none;
  padding: 0;
  margin: var(--space-2) 0 0;
}
.rule-links li {
  display: grid;
  grid-template-columns: auto minmax(0, 1.15fr) minmax(0, 1fr) auto;
  gap: var(--space-3);
  align-items: center;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  padding: var(--space-1) var(--space-2);
}
.rule-links strong {
  font-size: var(--font-size-small);
}
.rule-links strong,
.rule-links__context {
  overflow-wrap: anywhere;
  min-width: 0;
}
.rule-links__context {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.rule-links li button {
  color: var(--fg-heading);
  background: transparent;
  border: 0;
  padding: var(--space-1);
  cursor: pointer;
}
/* Linking stays secondary and uses the Business Rule identity rather than the primary action. */
.rule-links header .button.button-secondary {
  color: var(--entity-business-rule-color);
  border-color: var(--entity-business-rule-color);
  padding: var(--space-1) var(--space-3);
  min-height: var(--space-6);
}
.rule-links header .button.button-secondary:hover {
  background: var(--entity-business-rule-background);
}
@media (max-width: 600px) {
  .rule-links li {
    grid-template-columns: auto minmax(0, 1fr) auto;
  }
  .rule-links__context {
    grid-column: 2;
  }
  .rule-links li button {
    grid-column: 3;
    grid-row: 1 / 3;
  }
}
</style>
