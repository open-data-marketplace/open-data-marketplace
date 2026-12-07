<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import { useRetryableSearch } from '../../composables/useRetryableSearch';
import RetryNotice from './RetryNotice.vue';
import type { DomainStewardPerson } from '../../services/domains';
import InitialsAvatar from './InitialsAvatar.vue';

const props = withDefaults(
  defineProps<{
    id: string;
    label: string;
    modelValue: DomainStewardPerson | null;
    search: (query: string, signal?: AbortSignal) => Promise<DomainStewardPerson[]>;
    disabled?: boolean;
    required?: boolean;
    helperText?: string;
    fieldError?: string;
    searchOnMount?: boolean;
  }>(),
  {
    required: true,
    helperText: '',
    fieldError: '',
    searchOnMount: true,
  },
);

const emit = defineEmits<{
  'update:modelValue': [person: DomainStewardPerson | null];
}>();

const query = ref('');
const lookup = useRetryableSearch((value: string, signal) => props.search(value, signal));
const results = computed(() => lookup.result.value ?? []);
const { loading, error, hasSearched, retrying } = lookup;
const isOpen = ref(false);
const activeIndex = ref(-1);
const input = ref<HTMLInputElement | null>(null);

function displayResults(value: string) {
  // Retain the exact typed query while immediately cancelling obsolete suggestions.
  query.value = value;
  isOpen.value = true;
  activeIndex.value = -1;
  lookup.run(value, 200);
}
function searchPeople(value: string) {
  // Initial and explicit cleared-selection lookups do not need a typing delay.
  isOpen.value = true;
  activeIndex.value = -1;
  lookup.run(value);
}
function retrySearch() {
  // Keep typing focus after the recovery control disappears on success.
  if (props.disabled) return;
  lookup.retry();
  void nextTick(() => input.value?.focus());
}
function closeSearch() {
  // Closing invalidates late responses without discarding the current search text or failure.
  isOpen.value = false;
  activeIndex.value = -1;
  lookup.cancel();
}
function leavePicker(event: FocusEvent) {
  // Moving to Retry or a person option stays inside this picker; leaving cancels pending work.
  if (
    !(event.relatedTarget instanceof Node) ||
    !(event.currentTarget as Element).contains(event.relatedTarget)
  )
    closeSearch();
}
watch(results, (people) => {
  activeIndex.value = people.length ? 0 : -1;
});
watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) closeSearch();
  },
);

function select(person: DomainStewardPerson) {
  emit('update:modelValue', person);
  lookup.reset();
  query.value = '';
  isOpen.value = false;
}

function clearSelection() {
  emit('update:modelValue', null);
  void searchPeople('');
}

function openSearch() {
  if (props.disabled) return;
  isOpen.value = true;
  if (!hasSearched.value && !loading.value) displayResults(query.value);
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown' && results.value.length) {
    event.preventDefault();
    isOpen.value = true;
    activeIndex.value = (activeIndex.value + 1) % results.value.length;
  } else if (event.key === 'ArrowUp' && results.value.length) {
    event.preventDefault();
    isOpen.value = true;
    activeIndex.value = (activeIndex.value - 1 + results.value.length) % results.value.length;
  } else if (event.key === 'Enter' && isOpen.value) {
    event.preventDefault();
    const selected = results.value[activeIndex.value];
    if (selected) select(selected);
  } else if (event.key === 'Escape' && isOpen.value) {
    event.preventDefault();
    closeSearch();
  }
}

onMounted(() => {
  if (props.searchOnMount && !props.disabled) searchPeople('');
});
</script>

<template>
  <div class="person-select" @focusout="leavePicker">
    <label class="person-select__label" :for="id">
      {{ label }}<span v-if="required" aria-hidden="true"> *</span>
    </label>
    <div
      v-if="modelValue"
      class="person-select__selected"
      role="group"
      :aria-label="`${label}${required ? ' (required)' : ''}`"
      :aria-describedby="
        [helperText ? `${id}-help` : '', fieldError ? `${id}-error` : '']
          .filter(Boolean)
          .join(' ') || undefined
      "
    >
      <InitialsAvatar :name="modelValue.display_name" size="small" />
      <span class="person-select__selected-copy">
        <strong>{{ modelValue.display_name }}</strong>
        <small>{{ modelValue.email }}</small>
      </span>
      <button
        type="button"
        class="person-select__clear"
        :aria-label="`Remove ${modelValue.display_name} selection`"
        :aria-describedby="fieldError ? `${id}-error` : undefined"
        :disabled="disabled"
        @click="clearSelection"
      >
        Clear
      </button>
    </div>
    <template v-else>
      <input
        :id="id"
        ref="input"
        class="person-select__input"
        type="search"
        role="combobox"
        aria-autocomplete="list"
        :aria-expanded="isOpen"
        :aria-controls="`${id}-results`"
        :aria-activedescendant="
          isOpen && activeIndex >= 0 ? `${id}-option-${results[activeIndex]?.id}` : undefined
        "
        :aria-label="label"
        :aria-required="required"
        :aria-invalid="fieldError ? 'true' : undefined"
        :aria-describedby="
          [helperText ? `${id}-help` : '', fieldError ? `${id}-error` : '']
            .filter(Boolean)
            .join(' ') || undefined
        "
        autocomplete="off"
        placeholder="Search by name or email..."
        :value="query"
        :disabled="disabled"
        @focus="openSearch"
        @input="displayResults(($event.target as HTMLInputElement).value)"
        @keydown="handleKeydown"
      />
      <div
        v-if="isOpen && (loading || error || hasSearched)"
        :id="`${id}-results`"
        class="person-select__results"
        :role="results.length && !loading && !error ? 'listbox' : undefined"
        :aria-label="`${label} search results`"
      >
        <RetryNotice
          v-if="error || retrying"
          message="Users couldn't be loaded. Your search is kept."
          :pending="loading"
          :disabled="disabled"
          @retry="retrySearch"
        />
        <p v-else-if="loading" role="status">Searching users...</p>
        <p v-else-if="!results.length && query">No matching users found.</p>
        <p v-else-if="!results.length">No users available.</p>
        <button
          v-for="(person, index) in results"
          :id="`${id}-option-${person.id}`"
          :key="person.id"
          type="button"
          role="option"
          :class="{ 'person-select__option--active': index === activeIndex }"
          :aria-selected="false"
          @mouseenter="activeIndex = index"
          @click="select(person)"
        >
          <InitialsAvatar :name="person.display_name" size="small" />
          <span class="person-select__option-copy">
            <strong>{{ person.display_name }}</strong>
            <small>{{ person.email }}</small>
          </span>
        </button>
      </div>
    </template>
    <p v-if="helperText" :id="`${id}-help`" class="person-select__helper">
      {{ helperText }}
    </p>
    <p v-if="fieldError" :id="`${id}-error`" class="person-select__error" role="alert">
      {{ fieldError }}
    </p>
  </div>
</template>

<style scoped>
.person-select {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
}
.person-select__label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.person-select__helper {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.person-select__error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.person-select__input {
  width: 100%;
  min-height: var(--form-select-height);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
}
.person-select__input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  border-color: var(--focus-ring);
}
.person-select__selected {
  display: flex;
  min-height: 56px;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.person-select__selected-copy,
.person-select__option-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.person-select__selected-copy {
  flex: 1;
}
.person-select__selected-copy strong,
.person-select__option-copy strong {
  overflow: hidden;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.person-select__selected-copy small,
.person-select__option-copy small {
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.person-select__clear {
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-caption);
  cursor: pointer;
}
.person-select__results {
  /* Recovery and result menus stay below the retained query instead of covering it. */
  position: absolute;
  top: 100%;
  z-index: 2;
  width: 100%;
  max-height: 240px;
  margin: var(--space-1) 0 0;
  padding: var(--space-1);
  overflow-y: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  list-style: none;
}
.person-select:has(.person-select__results) {
  position: relative;
}
.person-select__results p {
  margin: 0;
  padding: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.person-select__results button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  text-align: left;
  cursor: pointer;
  /* Person names and their icons stay readable on the results surface. */
  color: var(--fg-primary);
}
.person-select__results button:hover,
.person-select__results button:focus-visible,
.person-select__option--active {
  outline: 0;
  background: var(--bg-subtle);
}
/* Keyboard users can distinguish the focused person from other highlighted results. */
.person-select__results button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>
