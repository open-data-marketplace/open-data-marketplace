<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, useId, watch } from 'vue';
import { Check, ChevronDown, Database, Search } from '@lucide/vue';

const props = defineProps<{
  label: string;
  catalogs: string[];
  modelValue: string | null;
  disabled: boolean;
}>();
const emit = defineEmits<{ 'update:modelValue': [value: string | null] }>();
const id = useId();
const container = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const search = ref<HTMLInputElement>();
const results = ref<HTMLUListElement>();
const open = ref(false);
const above = ref(false);
const query = ref('');
const activeIndex = ref(0);
const number = new Intl.NumberFormat();
let pointerInside = false;

// Filter this Source's live catalog snapshot by name without another provider round trip.
const term = computed(() => query.value.trim().toLocaleLowerCase());
const matching = computed(() =>
  props.catalogs.filter((name) => name.toLocaleLowerCase().includes(term.value)),
);
const options = computed(() => [
  ...matching.value.map((name) => {
    const first = name.toLocaleLowerCase().indexOf(term.value);
    const end = first + term.value.length;
    return {
      value: name,
      label: name,
      segments: [name.slice(0, first), name.slice(first, end), name.slice(end)],
    };
  }),
  ...(props.modelValue && !query.value.trim()
    ? [{ value: null, label: 'Clear assignment', segments: null }]
    : []),
]);
const optionId = (index: number) => `${id}-option-${index}`;
watch(query, () => {
  activeIndex.value = 0;
});

function revealActiveOption() {
  // Scroll inside the result list so opening a picker never moves the Source page.
  const list = results.value;
  const option = document.getElementById(optionId(activeIndex.value));
  if (!list || !option) return;
  const viewport = list.getBoundingClientRect();
  const bounds = option.getBoundingClientRect();
  if (bounds.top < viewport.top) list.scrollTop -= viewport.top - bounds.top;
  else if (bounds.bottom > viewport.bottom) list.scrollTop += bounds.bottom - viewport.bottom;
}

async function show() {
  if (open.value) {
    close();
    return;
  }
  const bounds = trigger.value?.getBoundingClientRect();
  above.value = !!bounds && window.innerHeight - bounds.bottom < 348 && bounds.top > 348;
  query.value = '';
  activeIndex.value = Math.max(
    0,
    options.value.findIndex(({ value }) => value === props.modelValue),
  );
  open.value = true;
  await nextTick();
  search.value?.focus({ preventScroll: true });
  revealActiveOption();
}

function close(restoreFocus = true) {
  open.value = false;
  if (restoreFocus) trigger.value?.focus({ preventScroll: true });
}

function select(value: string | null) {
  emit('update:modelValue', value);
  close();
}

function onFocusOut(event: FocusEvent) {
  // Native scrollbar interaction can blur search without moving focus to another element.
  if (
    !pointerInside &&
    event.relatedTarget instanceof Node &&
    !container.value?.contains(event.relatedTarget)
  )
    close(false);
}

function onOutsidePointer(event: PointerEvent | MouseEvent) {
  // Track scrollbar gestures before they move focus to the page; outside presses still dismiss immediately.
  pointerInside = event.target instanceof Node && !!container.value?.contains(event.target);
  if (!pointerInside) close(false);
}
function onPointerEnd() {
  // Restore search focus after native scrollbar dragging so typing and Escape keep working.
  if (pointerInside && open.value && !container.value?.contains(document.activeElement))
    search.value?.focus({ preventScroll: true });
  pointerInside = false;
}
onMounted(() => {
  // Native scrollbars may emit mouse events instead of pointer events on some platforms.
  document.addEventListener('pointerdown', onOutsidePointer, true);
  document.addEventListener('mousedown', onOutsidePointer, true);
  document.addEventListener('pointerup', onPointerEnd, true);
  document.addEventListener('mouseup', onPointerEnd, true);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onOutsidePointer, true);
  document.removeEventListener('mousedown', onOutsidePointer, true);
  document.removeEventListener('pointerup', onPointerEnd, true);
  document.removeEventListener('mouseup', onPointerEnd, true);
});

async function onKeydown(event: KeyboardEvent) {
  // Keep focus on search so keyboard users can navigate and then continue typing.
  if (event.key === 'Escape') {
    event.preventDefault();
    close();
  } else if (event.key === 'Enter') {
    event.preventDefault();
    const option = options.value[activeIndex.value];
    if (option) select(option.value);
  } else if (['ArrowDown', 'ArrowUp'].includes(event.key) && options.value.length) {
    event.preventDefault();
    const step = event.key === 'ArrowDown' ? 1 : -1;
    activeIndex.value = Math.max(0, Math.min(options.value.length - 1, activeIndex.value + step));
    await nextTick();
    revealActiveOption();
  }
}
</script>

<template>
  <div ref="container" class="catalog-picker" @focusout="onFocusOut">
    <button
      ref="trigger"
      type="button"
      class="catalog-picker__trigger"
      :aria-label="`${label}: ${modelValue ?? 'Select a catalog'}`"
      aria-haspopup="listbox"
      :aria-controls="open ? id : undefined"
      :aria-expanded="open"
      :disabled="disabled"
      @click="show"
    >
      <span>{{ modelValue ?? 'Select a catalog' }}</span>
      <ChevronDown :size="16" aria-hidden="true" />
    </button>
    <div
      v-if="open"
      class="catalog-picker__popup"
      :class="{ 'catalog-picker__popup--above': above }"
    >
      <label class="catalog-picker__search">
        <Search :size="17" aria-hidden="true" />
        <input
          ref="search"
          v-model="query"
          role="combobox"
          aria-label="Search catalogs"
          :aria-controls="id"
          aria-expanded="true"
          aria-autocomplete="list"
          :aria-activedescendant="options.length ? optionId(activeIndex) : undefined"
          type="text"
          placeholder="Search catalogs"
          autocomplete="off"
          spellcheck="false"
          @keydown="onKeydown"
        />
      </label>
      <div class="catalog-picker__caption" role="status">
        {{ number.format(matching.length) }} {{ matching.length === 1 ? 'match' : 'matches' }} out
        of {{ number.format(catalogs.length) }} catalogs
      </div>
      <ul :id="id" ref="results" class="catalog-picker__results" role="listbox" :aria-label="label">
        <li
          v-for="(option, index) in options"
          :id="optionId(index)"
          :key="option.value ?? ''"
          role="option"
          :aria-selected="option.value !== null && option.value === modelValue"
          :class="{ 'catalog-picker__option--active': index === activeIndex }"
          @mousedown.prevent
          @click="select(option.value)"
        >
          <Database :size="15" aria-hidden="true" />
          <span v-if="option.segments"
            >{{ option.segments[0] }}<strong>{{ option.segments[1] }}</strong
            >{{ option.segments[2] }}</span
          >
          <span v-else>{{ option.label }}</span>
          <small v-if="option.value !== null && option.value === modelValue"
            ><Check :size="13" aria-hidden="true" /> Selected</small
          >
        </li>
      </ul>
      <p v-if="!options.length" class="catalog-picker__caption">No matching catalogs</p>
      <div class="catalog-picker__help">↑ ↓ Navigate · Enter to select · Esc to close</div>
    </div>
  </div>
</template>

<style scoped>
.catalog-picker {
  position: relative;
}
.catalog-picker__trigger,
.catalog-picker__search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  min-height: 40px;
  padding: 0 var(--space-3);
}
.catalog-picker__trigger {
  justify-content: space-between;
  text-align: left;
  width: 100%;
}
.catalog-picker__trigger span {
  overflow-wrap: anywhere;
}
.catalog-picker__trigger svg {
  flex: none;
}
.catalog-picker__trigger[aria-expanded='true'],
.catalog-picker__search:focus-within {
  border-color: var(--focus-ring);
  box-shadow: 0 0 0 1px var(--focus-ring);
}
.catalog-picker__popup {
  position: absolute;
  inset-inline: 0;
  top: calc(100% + var(--space-1));
  z-index: 5;
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.catalog-picker__popup--above {
  top: auto;
  bottom: calc(100% + var(--space-1));
}
.catalog-picker__search {
  margin: var(--space-3);
}
.catalog-picker__search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
}
.catalog-picker__search input:focus-visible {
  outline: 0;
  box-shadow: none;
}
.catalog-picker__caption,
.catalog-picker__help {
  padding: var(--space-2) var(--space-3);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.catalog-picker__results {
  max-height: 208px;
  overflow: auto;
  padding: 0;
  margin: 0;
  list-style: none;
}
.catalog-picker__results li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 34px;
  padding: var(--space-1) var(--space-3);
  border-top: 1px solid var(--border-subtle);
  cursor: pointer;
  overflow-wrap: anywhere;
}
.catalog-picker__results li:hover,
.catalog-picker__results .catalog-picker__option--active {
  background: var(--status-success-bg);
}
.catalog-picker__results svg {
  flex: none;
  color: var(--status-success);
}
.catalog-picker__results small {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  margin-inline-start: auto;
  color: var(--status-success);
  white-space: nowrap;
}
.catalog-picker__help {
  border-top: 1px solid var(--border-default);
  background: var(--bg-canvas);
}
</style>
