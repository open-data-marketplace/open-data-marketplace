<script setup lang="ts">
import { Info, X } from '@lucide/vue';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import { getSodaTargetCatalogs } from '../../services/sodaMappings';
import type { SodaCatalogChoice } from '../../services/generated/soda_catalog_choice';
import type { SodaCatalogSelection } from '../../services/generated/soda_catalog_selection';

const props = defineProps<{
  target: SodaCatalogSelection;
  reservations: ReadonlyMap<string, string>;
  confirmRemoval?: (catalog: SodaCatalogChoice) => Promise<boolean>;
}>();
const emit = defineEmits<{ close: []; apply: [catalogs: SodaCatalogChoice[]] }>();
const dialog = ref<HTMLDialogElement>();
const rows = ref<SodaCatalogChoice[]>([]);
const selected = ref(new Map(props.target.catalogs.map((catalog) => [catalog.id, catalog])));
const query = ref('');
const filter = ref<'all' | 'selected' | 'unselected'>('all');
const loading = ref(true);
const error = ref('');
const explanation = ref<number>();
const page = ref(0);
const pageSize = 50;
// Keep stale selections visible until removed, even if they no longer appear in the inventory.
const choices = computed(() => {
  const live = new Map(rows.value.map((row) => [row.id, row]));
  for (const old of selected.value.values()) {
    if (old.available === false || live.get(old.id)?.locator !== old.locator)
      live.set(old.id, {
        ...old,
        available: false,
        conflict: 'Saved catalog moved or is unavailable. Unselect it to repair the selection.',
      });
  }
  return [...live.values()];
});
const filtered = computed(() =>
  choices.value.filter(
    (row) =>
      row.name.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase()) &&
      (filter.value === 'all' || selected.value.has(row.id) === (filter.value === 'selected')),
  ),
);
const visible = computed(() =>
  filtered.value.slice(page.value * pageSize, (page.value + 1) * pageSize),
);
const counts = computed(() => ({
  all: choices.value.length,
  selected: selected.value.size,
  unselected: choices.value.length - selected.value.size,
}));
watch([query, filter], () => {
  page.value = 0;
});
watch(filtered, () => {
  page.value = Math.min(page.value, Math.max(0, Math.ceil(filtered.value.length / pageSize) - 1));
});
function conflict(row: SodaCatalogChoice) {
  const owner = props.reservations.get(row.normalized_name);
  if (owner)
    return `Catalog “${row.name}” is already selected in “${owner}”. Unselect it there before selecting it here.`;
  return row.conflict ?? '';
}
async function toggle(row: SodaCatalogChoice, event: Event) {
  if (selected.value.has(row.id)) {
    if (props.confirmRemoval) {
      if (event.currentTarget instanceof HTMLInputElement) event.currentTarget.checked = true;
      if (!(await props.confirmRemoval(row))) return;
    }
    selected.value.delete(row.id);
  } else if (row.available !== false && !conflict(row)) selected.value.set(row.id, row);
}
async function load() {
  loading.value = true;
  error.value = '';
  try {
    rows.value = await getSodaTargetCatalogs(props.target.source_system_id);
  } catch (caught) {
    error.value =
      caught instanceof ApiError ? caught.message : 'Unable to load catalogs. Try again.';
  } finally {
    loading.value = false;
  }
}
onMounted(() => {
  dialog.value?.showModal();
  void load();
});
onBeforeUnmount(() => {
  if (dialog.value?.open) dialog.value.close();
});
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="soda-catalog-picker"
      aria-labelledby="soda-catalog-picker-title"
      @cancel.prevent="emit('close')"
    >
      <header class="soda-catalog-picker__header">
        <div>
          <h2 id="soda-catalog-picker-title">Select catalogs</h2>
          <p>
            {{ target.name
            }}<template v-if="!loading && !error"> · {{ rows.length }} available catalogs</template>
          </p>
        </div>
        <button
          class="secondary-button"
          type="button"
          aria-label="Close catalog selection"
          @click="emit('close')"
        >
          <X :size="16" aria-hidden="true" />
        </button>
      </header>
      <div v-if="!error" class="soda-catalog-picker__toolbar">
        <label for="soda-catalog-search">Search catalogs</label>
        <input
          id="soda-catalog-search"
          v-model="query"
          type="search"
          class="glossary-form-control"
        />
        <div class="soda-catalog-picker__actions" role="group" aria-label="Catalog filter">
          <button
            v-for="mode in ['all', 'selected', 'unselected'] as const"
            :key="mode"
            class="secondary-button"
            type="button"
            :aria-pressed="filter === mode"
            @click="filter = mode"
          >
            {{ { all: 'All', selected: 'Selected', unselected: 'Unselected' }[mode] }} ({{
              counts[mode]
            }})
          </button>
        </div>
      </div>
      <p v-if="loading" role="status">Loading catalogs…</p>
      <div v-else-if="error" role="alert">
        <p>{{ error }}</p>
        <button type="button" class="secondary-button" @click="load">Retry</button>
      </div>
      <p v-else-if="!visible.length" role="status">No catalogs match this view.</p>
      <ul v-else class="soda-catalog-picker__list">
        <li
          v-for="row in visible"
          :key="row.id"
          :class="{ 'soda-catalog-picker__conflict': conflict(row) }"
        >
          <label>
            <input
              type="checkbox"
              :checked="selected.has(row.id)"
              :disabled="!selected.has(row.id) && (!!conflict(row) || row.available === false)"
              @change="toggle(row, $event)"
            />
            {{ row.name }}
          </label>
          <button
            v-if="conflict(row)"
            type="button"
            class="soda-catalog-picker__info"
            :aria-label="`Why is ${row.name} unavailable?`"
            :aria-describedby="`soda-catalog-conflict-${row.id}`"
            :aria-expanded="explanation === row.id"
            @click="explanation = explanation === row.id ? undefined : row.id"
          >
            <Info :size="16" aria-hidden="true" />
          </button>
          <span
            v-if="conflict(row)"
            :id="`soda-catalog-conflict-${row.id}`"
            class="soda-catalog-picker__explanation"
            >{{ conflict(row) }}</span
          >
        </li>
      </ul>
      <div v-if="filtered.length > pageSize" class="soda-catalog-picker__actions">
        <button type="button" class="secondary-button" :disabled="!page" @click="page--">
          Previous
        </button>
        <span
          >{{ page * pageSize + 1 }}–{{ Math.min((page + 1) * pageSize, filtered.length) }} of
          {{ filtered.length }}</span
        >
        <button
          type="button"
          class="secondary-button"
          :disabled="(page + 1) * pageSize >= filtered.length"
          @click="page++"
        >
          Next
        </button>
      </div>
      <footer class="soda-catalog-picker__footer">
        <div>
          <strong aria-live="polite"
            >{{ selected.size }} of {{ Math.max(rows.length, selected.size) }} selected</strong
          >
          <p>New catalogs are not selected automatically.</p>
        </div>
        <div class="soda-catalog-picker__actions">
          <button type="button" class="secondary-button" @click="emit('close')">Cancel</button>
          <button
            type="button"
            class="primary-button"
            :disabled="loading || !!error"
            @click="emit('apply', [...selected.values()])"
          >
            Apply selection
          </button>
        </div>
      </footer>
    </dialog>
  </Teleport>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.soda-catalog-picker {
  width: min(var(--tag-dialog-width), calc(100vw - var(--space-6)));
  max-height: calc(100dvh - var(--space-6));
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  color: var(--fg-primary);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  overflow: auto;
}
.soda-catalog-picker[open] {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.soda-catalog-picker__footer,
.soda-catalog-picker__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.soda-catalog-picker__header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--space-2);
}
.soda-catalog-picker__footer {
  justify-content: space-between;
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.soda-catalog-picker h2,
.soda-catalog-picker p {
  margin: 0;
  overflow-wrap: anywhere;
}
.soda-catalog-picker__toolbar {
  display: grid;
  gap: var(--space-2);
}
.soda-catalog-picker__toolbar button[aria-pressed='true'] {
  border-color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
}
.soda-catalog-picker__list {
  min-height: 0;
  max-height: 45dvh;
  margin: 0;
  padding: 0;
  overflow: auto;
  overscroll-behavior: contain;
  list-style: none;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.soda-catalog-picker__list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
}
.soda-catalog-picker__list li + li {
  border-top: var(--border-width) solid var(--border-default);
}
.soda-catalog-picker__list label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
.soda-catalog-picker__conflict {
  color: var(--fg-muted);
}
.soda-catalog-picker__info {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  border: 0;
  background: transparent;
  color: inherit;
}
.soda-catalog-picker__explanation {
  /* Keep the centered dialog from shifting the info button away from the pointer. */
  grid-column: 1 / -1;
  font-size: var(--font-size-small);
  opacity: 0;
  text-align: start;
  overflow-wrap: anywhere;
}
.soda-catalog-picker__info:is(:hover, :focus-visible, [aria-expanded='true'])
  + .soda-catalog-picker__explanation {
  opacity: 1;
}
</style>
