<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { CircleCheck, Shapes, Tag } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import {
  lookupRuleLinks,
  type RuleLinkKind,
  type BusinessRuleLookupItem,
} from '../../services/businessRules';
const props = defineProps<{ kind: RuleLinkKind; selected: BusinessRuleLookupItem[] }>();
const emit = defineEmits<{ close: []; apply: [items: BusinessRuleLookupItem[]] }>();
// The dialog owns a pending selection; Cancel never mutates the form's explicit links.
const pending = ref(new Map(props.selected.map((item) => [item.id, item])));
const search = ref('');
const offset = ref(0);
const items = ref<BusinessRuleLookupItem[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref('');
let controller: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
let sequence = 0;
const title = computed(() => (props.kind === 'checks' ? 'Link checks' : `Add ${props.kind}`));
// Keep the existing lookup context and explicit pending selection for every relationship kind.
const presentation = computed(
  () =>
    ({
      entities: {
        icon: Shapes,
        subtitle: 'Select logical entities this business rule applies to.',
        context: 'Logical data model',
        singular: 'entity',
      },
      attributes: {
        icon: Tag,
        subtitle: 'Select logical attributes this business rule applies to.',
        context: 'Parent entity / model',
        singular: 'attribute',
      },
      checks: {
        icon: CircleCheck,
        subtitle: 'Select data quality checks that implement or evidence this business rule.',
        context: 'Asset / Source System',
        singular: 'check',
      },
    })[props.kind],
);
const actionLabel = computed(
  () =>
    `${props.kind === 'checks' ? 'Link' : 'Add'} ${pending.value.size} ${pending.value.size === 1 ? presentation.value.singular : props.kind}`,
);
async function load() {
  // Only the latest query may replace this page, while pending choices survive pagination.
  const current = ++sequence;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    const page = await lookupRuleLinks(
      props.kind,
      search.value.trim(),
      offset.value,
      controller.signal,
    );
    if (current !== sequence) return;
    items.value = page.items;
    total.value = page.total;
  } catch (caught) {
    if (current === sequence)
      error.value = caught instanceof Error ? caught.message : 'Choices could not be loaded.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
function toggle(item: BusinessRuleLookupItem, checked: boolean) {
  // Stable identities prevent duplicates across pages and repeated searches.
  if (checked) pending.value.set(item.id, item);
  else pending.value.delete(item.id);
}
watch(search, () => {
  ++sequence;
  controller?.abort();
  loading.value = true;
  offset.value = 0;
  clearTimeout(timer);
  timer = setTimeout(() => void load(), 250);
});
watch(offset, () => void load());
void load();
onBeforeUnmount(() => {
  ++sequence;
  controller?.abort();
  clearTimeout(timer);
});
</script>
<template>
  <MarketplaceDialog
    class="compact-picker"
    :title="title"
    :description="presentation.subtitle"
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <!-- The compact heading identifies the relationship without competing with results. -->
      <div class="picker-heading">
        <component :is="presentation.icon" aria-hidden="true" />
        <div>
          <h2 :id="titleId">{{ title }}</h2>
          <p :id="`${titleId}-description`">{{ presentation.subtitle }}</p>
        </div>
      </div>
    </template>
    <div class="picker-toolbar">
      <MarketplaceSearchField
        :id="`rule-picker-${kind}-search`"
        class="rule-picker__search"
        v-model="search"
        label="Search names or context"
        placeholder="Search names or context…"
        :max-length="255"
        compact
      />
    </div>
    <div class="picker-summary">
      <span role="status">{{ total }} results · {{ pending.size }} selected</span>
      <button type="button" class="picker-clear" :disabled="!pending.size" @click="pending.clear()">
        Clear
      </button>
    </div>
    <!-- Only results scroll so search and confirmation remain available. -->
    <div class="picker-results" :aria-busy="loading">
      <p v-if="loading" class="picker-message" role="status">Loading choices…</p>
      <div v-else-if="error" class="picker-message" role="alert">
        <p>{{ error }}</p>
        <button type="button" class="button button-secondary" @click="load">Retry</button>
      </div>
      <p v-else-if="!items.length" class="picker-message">No matching choices.</p>
      <table v-else :aria-label="title">
        <thead>
          <tr>
            <th scope="col" class="picker-checkbox"><span class="sr-only">Select</span></th>
            <th scope="col">Name</th>
            <th scope="col">{{ presentation.context }}</th>
            <th scope="col" class="picker-id">ID</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.id" :class="{ 'is-selected': pending.has(item.id) }">
            <td class="picker-checkbox">
              <input
                :id="`rule-picker-${kind}-${item.id}`"
                type="checkbox"
                :aria-label="`Select ${item.name}, ${item.context}, ID ${item.id}`"
                :checked="pending.has(item.id)"
                @change="toggle(item, ($event.target as HTMLInputElement).checked)"
              />
            </td>
            <td>
              <label :for="`rule-picker-${kind}-${item.id}`">{{ item.name }}</label>
            </td>
            <td class="picker-context">{{ item.context }}</td>
            <td class="picker-id">{{ item.id }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <nav class="rule-picker__actions" aria-label="Results pages">
      <button
        type="button"
        class="button button-secondary"
        :disabled="loading || offset === 0"
        @click="offset -= 25"
      >
        Previous
      </button>
      <span>{{ total ? offset + 1 : 0 }}–{{ Math.min(offset + 25, total) }} of {{ total }}</span>
      <button
        type="button"
        class="button button-secondary"
        :disabled="loading || offset + 25 >= total"
        @click="offset += 25"
      >
        Next
      </button>
    </nav>
    <template #footer>
      <span class="picker-selection">{{ pending.size }} selected</span>
      <button type="button" class="button button-secondary" @click="emit('close')">Cancel</button>
      <button
        type="button"
        class="button button-primary"
        @click="emit('apply', [...pending.values()])"
      >
        {{ actionLabel }}
      </button>
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
/* Limit compact shell styling to Business Rule relationship pickers. */
.compact-picker {
  width: min(51.25rem, calc(100vw - var(--space-6)));
  max-width: none;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: var(--radius-card);
}
.compact-picker :deep(.tag-dialog__heading) {
  flex: none;
  padding: var(--space-3) var(--space-5);
  align-items: center;
}
.compact-picker :deep(.tag-dialog__heading h2) {
  font-size: var(--font-size-card-title);
}
.compact-picker :deep(.tag-dialog__body) {
  display: flex;
  flex-direction: column;
  gap: 0;
  padding: 0;
  overflow: hidden;
}
.compact-picker :deep(.tag-dialog__footer) {
  flex: none;
  align-items: center;
}
.picker-heading {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}
.picker-heading > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: none;
  color: var(--fg-secondary);
}
.picker-toolbar,
.picker-summary {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-5);
  flex: none;
}
.rule-picker__search {
  width: 100%;
}
.rule-picker__search :deep(input:focus-visible) {
  /* The shared search container owns the focus ring. */
  outline: none;
}
.picker-summary {
  justify-content: space-between;
  padding-block: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.picker-clear {
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: inherit;
}
.picker-clear:disabled {
  color: var(--fg-secondary);
}
.picker-results {
  flex: 1;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
}
.picker-results table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: var(--font-size-small);
}
.picker-results th,
.picker-results td {
  height: var(--form-select-height);
  padding: var(--space-2) var(--space-3);
  text-align: left;
  border-bottom: var(--border-width) solid var(--border-subtle);
  overflow-wrap: anywhere;
}
.picker-results th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.picker-results .picker-checkbox {
  width: calc(var(--space-7) + var(--space-3));
  text-align: center;
}
.picker-checkbox input {
  margin: 0;
  vertical-align: middle;
}
.picker-results label {
  cursor: pointer;
  font-weight: var(--font-weight-semibold);
}
.picker-context,
.picker-id {
  color: var(--fg-secondary);
}
.picker-results .picker-id {
  width: var(--space-10);
  font-size: var(--font-size-caption);
}
.picker-results tr.is-selected {
  background: color-mix(in srgb, var(--action-bg) 8%, var(--bg-surface));
}
.picker-results tbody tr:hover {
  background: color-mix(in srgb, var(--action-bg) 12%, var(--bg-surface));
}
.picker-message {
  padding: var(--space-4) var(--space-5);
}
.rule-picker__actions {
  display: flex;
  flex: none;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.picker-selection {
  margin-right: auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
@media (max-width: 600px) {
  /* Wrap confirmation on phones while retaining usable table and checkbox columns. */
  .compact-picker :deep(.tag-dialog__heading),
  .compact-picker :deep(.tag-dialog__footer),
  .picker-toolbar,
  .picker-summary,
  .rule-picker__actions {
    padding-inline: var(--space-3);
  }
  .picker-results .picker-id {
    width: var(--space-8);
  }
  .picker-selection {
    flex-basis: 100%;
  }
}
</style>
