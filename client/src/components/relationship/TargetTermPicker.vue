<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import '../shared/editor-form.css';
import { computed, nextTick, ref, watch } from 'vue';
import { useRetryableSearch } from '../../composables/useRetryableSearch';
import RetryNotice from '../shared/RetryNotice.vue';
import type { BusinessTerm } from '../../services/businessTerms';
import { searchTargetTerms } from '../../services/relationships';
import {
  searchRelationshipTargetGlossaries,
  type RelationshipTargetGlossary,
} from '../../services/glossaries';

const props = withDefaults(
  defineProps<{
    id: string;
    contextGlossaryId: number;
    contextTermId: number;
    relationshipTypeId: number | null;
    excludeTermId?: number;
    glossaryNames: Map<number, string>;
    allowAdditionalGlossaries?: boolean | null;
    modelValue: BusinessTerm | null;
    disabled?: boolean;
    businessLayer?: boolean;
  }>(),
  { allowAdditionalGlossaries: true },
);
const emit = defineEmits<{ 'update:modelValue': [term: BusinessTerm | null] }>();
const container = computed(() => (props.businessLayer ? 'collection' : 'glossary'));
const containers = computed(() => (props.businessLayer ? 'collections' : 'glossaries'));
const concept = computed(() => (props.businessLayer ? 'concept' : 'term'));

const query = ref('');
const glossaryQuery = ref('');
const selectedGlossaries = ref<RelationshipTargetGlossary[]>([]);
const glossarySearchOpen = ref(false);
const activeGlossaryIndex = ref(-1);
const input = ref<HTMLInputElement | null>(null);
const glossaryInput = ref<HTMLInputElement | null>(null);
const sourceGlossary = computed<RelationshipTargetGlossary>(() => ({
  id: props.contextGlossaryId,
  name: props.glossaryNames.get(props.contextGlossaryId) ?? `Current ${container.value}`,
  description: '',
  business_term_count: 0,
  is_current_glossary: true,
}));
const effectiveGlossaries = computed(() => [sourceGlossary.value, ...selectedGlossaries.value]);
const effectiveGlossaryIds = computed(() => effectiveGlossaries.value.map(({ id }) => id));
const glossaryLookup = useRetryableSearch(
  (search: { query: string; sourceGlossaryId: number; excludeIds: number[] }, signal) =>
    searchRelationshipTargetGlossaries(
      search.sourceGlossaryId,
      search.query,
      search.excludeIds,
      signal,
    ),
);
const glossaryOptions = computed(() => glossaryLookup.result.value ?? []);
const {
  loading: searchingGlossaries,
  error: glossarySearchError,
  retrying: retryingGlossaries,
} = glossaryLookup;
const lookup = useRetryableSearch(
  async (
    criteria: {
      query: string;
      sourceTermId: number;
      glossaryIds: number[];
      relationshipTypeId: number | null;
      exclude?: number;
    },
    signal,
  ) => {
    // Every attempt captures the same query, glossary scope and excluded subject before awaiting the server.
    const found = await searchTargetTerms(
      criteria.query,
      criteria.sourceTermId,
      criteria.glossaryIds,
      criteria.relationshipTypeId,
      signal,
    );
    return found.filter((term) => term.id !== criteria.exclude);
  },
);
const results = computed(() => lookup.result.value ?? []);
const { loading: searching, error: searchError, retrying, hasSearched } = lookup;
const glossaryName = (glossaryId: number) =>
  effectiveGlossaries.value.find(({ id }) => id === glossaryId)?.name ??
  props.glossaryNames.get(glossaryId) ??
  `Another ${container.value}`;
const snippet = (text: string) => (text.length > 140 ? `${text.slice(0, 140)}…` : text);
const termCountLabel = (count: number) =>
  `${count} ${props.businessLayer ? 'concept' : 'business term'}${count === 1 ? '' : 's'}`;
const noExternalGlossaries = computed(() => glossaryOptions.value.length === 0);
const canAddOtherGlossaries = computed(() => props.allowAdditionalGlossaries);
function runGlossarySearch(delay = 0) {
  if (!glossarySearchOpen.value) return;
  glossaryLookup.run(
    {
      query: glossaryQuery.value,
      sourceGlossaryId: props.contextGlossaryId,
      excludeIds: effectiveGlossaryIds.value,
    },
    delay,
  );
}
function runSearch(delay = 0) {
  // Each request carries the complete selected scope so stale results cannot mix glossaries.
  lookup.run(
    {
      query: query.value,
      sourceTermId: props.contextTermId,
      glossaryIds: effectiveGlossaryIds.value,
      relationshipTypeId: props.relationshipTypeId,
      exclude: props.excludeTermId,
    },
    delay,
  );
}
function retrySearch() {
  // Selection is never submitted by retrying a read; return focus to the retained query.
  lookup.retry();
  void nextTick(() => input.value?.focus());
}
function retryGlossarySearch() {
  glossaryLookup.retry();
  void nextTick(() => glossaryInput.value?.focus());
}
function openGlossarySearch() {
  glossarySearchOpen.value = true;
  runGlossarySearch();
  void nextTick(() => glossaryInput.value?.focus());
}
function toggleGlossarySearch() {
  if (glossarySearchOpen.value) {
    glossarySearchOpen.value = false;
    glossaryQuery.value = '';
    activeGlossaryIndex.value = -1;
    glossaryLookup.cancel();
    return;
  }
  openGlossarySearch();
}
function chooseGlossary(glossary: RelationshipTargetGlossary) {
  if (
    glossary.id === props.contextGlossaryId ||
    selectedGlossaries.value.some(({ id }) => id === glossary.id)
  ) {
    return;
  }
  selectedGlossaries.value = [...selectedGlossaries.value, glossary];
  activeGlossaryIndex.value = -1;
  void nextTick(() => glossaryInput.value?.focus());
}
function removeGlossary(glossaryId: number) {
  selectedGlossaries.value = selectedGlossaries.value.filter(({ id }) => id !== glossaryId);
  if (props.modelValue?.glossary_id === glossaryId) emit('update:modelValue', null);
}
function onGlossaryKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') {
    event.preventDefault();
    if (!glossarySearchOpen.value) openGlossarySearch();
    activeGlossaryIndex.value = Math.min(
      activeGlossaryIndex.value + 1,
      glossaryOptions.value.length - 1,
    );
  } else if (event.key === 'ArrowUp') {
    event.preventDefault();
    activeGlossaryIndex.value = Math.max(activeGlossaryIndex.value - 1, 0);
  } else if (event.key === 'Enter' && glossarySearchOpen.value) {
    const option =
      glossaryOptions.value[activeGlossaryIndex.value] ??
      (glossaryOptions.value.length === 1 ? glossaryOptions.value[0] : undefined);
    if (option) {
      event.preventDefault();
      chooseGlossary(option);
    }
  } else if (event.key === 'Escape') {
    glossarySearchOpen.value = false;
    glossaryQuery.value = '';
    activeGlossaryIndex.value = -1;
    glossaryLookup.cancel();
  } else if (event.key === 'Tab') {
    glossarySearchOpen.value = false;
    glossaryLookup.cancel();
  }
}
function closeGlossarySearch(event: FocusEvent) {
  const container = event.currentTarget as HTMLElement;
  if (event.relatedTarget instanceof Node && container.contains(event.relatedTarget)) return;
  void nextTick(() => {
    if (glossarySearchOpen.value && container.contains(document.activeElement)) return;
    glossarySearchOpen.value = false;
    glossaryQuery.value = '';
    activeGlossaryIndex.value = -1;
    glossaryLookup.cancel();
  });
}
watch([glossaryQuery, () => effectiveGlossaryIds.value.join(',')], () => runGlossarySearch(250), {
  flush: 'sync',
});
watch(glossaryQuery, () => {
  activeGlossaryIndex.value = -1;
});
watch(
  [
    query,
    effectiveGlossaryIds,
    () => props.contextTermId,
    () => props.excludeTermId,
    () => props.relationshipTypeId,
  ],
  () => runSearch(250),
  { flush: 'sync' },
);
watch(
  () => [props.contextGlossaryId, props.contextTermId],
  () => {
    selectedGlossaries.value = [];
    emit('update:modelValue', null);
  },
);
watch(
  () => props.modelValue,
  (term) => {
    if (
      term &&
      term.glossary_id !== props.contextGlossaryId &&
      !selectedGlossaries.value.some(({ id }) => id === term.glossary_id)
    ) {
      selectedGlossaries.value = [
        ...selectedGlossaries.value,
        {
          id: term.glossary_id,
          name: props.glossaryNames.get(term.glossary_id) ?? 'Another glossary',
          description: '',
          business_term_count: 0,
          is_current_glossary: false,
        },
      ];
    }
  },
);
watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) {
      lookup.cancel();
      glossaryLookup.cancel();
    }
  },
);
runSearch();
</script>

<template>
  <fieldset class="target-picker" :disabled="disabled">
    <legend>Target {{ concept }} <span aria-hidden="true">*</span></legend>
    <section class="target-picker__scope" :aria-labelledby="`${id}-glossary-scope-label`">
      <div class="target-picker__scope-heading">
        <h4 :id="`${id}-glossary-scope-label`">Search in {{ containers }}</h4>
        <p>
          Select {{ containers }} to search for target {{ concept }}s. The current
          {{ container }} is included by default.
        </p>
      </div>
      <div class="target-picker__scope-chips" aria-label="Selected glossary search scope">
        <span
          v-for="glossary in effectiveGlossaries"
          :key="glossary.id"
          class="target-picker__scope-chip"
          :class="{ 'target-picker__scope-chip--current': glossary.is_current_glossary }"
        >
          <EntityIcon entity-type="glossary" size="xs" />
          <span class="target-picker__scope-name">{{ glossary.name }}</span>
          <span v-if="glossary.is_current_glossary" class="target-picker__current">
            Current {{ container }}
          </span>
          <button
            v-else
            type="button"
            class="target-picker__remove-glossary"
            :aria-label="`Remove ${glossary.name} from search scope`"
            :disabled="disabled"
            @click="removeGlossary(glossary.id)"
          >
            <span aria-hidden="true">×</span>
          </button>
        </span>
        <button
          v-if="canAddOtherGlossaries !== false"
          :id="`${id}-glossary-add`"
          type="button"
          class="secondary-button target-picker__add-glossary"
          :aria-expanded="glossarySearchOpen"
          :aria-controls="`${id}-glossary-selector`"
          :disabled="disabled || canAddOtherGlossaries !== true"
          @click="toggleGlossarySearch"
        >
          Add other {{ containers }}
        </button>
      </div>
      <p v-if="canAddOtherGlossaries === false" class="target-picker__message">
        The current {{ container }} does not allow outgoing cross-{{ container }} relationships.
      </p>
      <p v-else-if="canAddOtherGlossaries === null" class="target-picker__message" role="status">
        Relationship settings for this {{ container }} could not be loaded.
      </p>
      <div
        v-if="glossarySearchOpen"
        :id="`${id}-glossary-selector`"
        class="target-picker__glossary-selector"
        @focusout="closeGlossarySearch"
      >
        <label :for="`${id}-glossary-search`">Search {{ containers }}</label>
        <input
          :id="`${id}-glossary-search`"
          ref="glossaryInput"
          v-model="glossaryQuery"
          class="glossary-form-control"
          type="search"
          autocomplete="off"
          :placeholder="`Search ${containers}...`"
          role="combobox"
          aria-autocomplete="list"
          :aria-expanded="glossarySearchOpen"
          :aria-controls="`${id}-glossary-options`"
          :aria-activedescendant="
            activeGlossaryIndex >= 0 ? `${id}-glossary-option-${activeGlossaryIndex}` : undefined
          "
          @focus="glossarySearchOpen = true"
          @keydown="onGlossaryKeydown"
        />
        <p class="target-picker__glossary-status" role="status">
          <template v-if="searchingGlossaries">Searching {{ containers }}…</template>
          <template v-else-if="glossarySearchError" />
          <template v-else-if="noExternalGlossaries && glossaryQuery">
            No matching {{ containers }} found. Try another search term.
          </template>
          <template v-else-if="noExternalGlossaries">
            No other {{ containers }} are currently available for relationships.
          </template>
          <template v-else>
            {{ glossaryOptions.length }}
            {{ glossaryOptions.length === 1 ? container : containers }} found
          </template>
        </p>
        <RetryNotice
          v-if="glossarySearchError || retryingGlossaries"
          :message="`${businessLayer ? 'Collections' : 'Glossaries'} could not be searched. Your query is kept.`"
          :pending="searchingGlossaries"
          :disabled="disabled"
          @retry="retryGlossarySearch"
        />
        <ul
          v-if="glossaryOptions.length"
          :id="`${id}-glossary-options`"
          class="target-picker__glossary-options"
          role="listbox"
          :aria-label="`Available relationship ${containers}`"
        >
          <li
            v-for="(glossary, index) in glossaryOptions"
            :id="`${id}-glossary-option-${index}`"
            :key="glossary.id"
            role="option"
            :aria-selected="false"
            :aria-label="`${glossary.name}. ${glossary.description || 'No description available'}. ${termCountLabel(glossary.business_term_count)}`"
            :class="{ 'target-picker__glossary-option--active': activeGlossaryIndex === index }"
            @mousedown.prevent
            @click="chooseGlossary(glossary)"
          >
            <EntityIcon entity-type="glossary" size="sm" />
            <span class="target-picker__glossary-option-copy">
              <strong>{{ glossary.name }}</strong>
              <span class="target-picker__glossary-description" :title="glossary.description">
                {{ glossary.description || 'No description available' }}
              </span>
              <span>{{ termCountLabel(glossary.business_term_count) }}</span>
            </span>
            <span class="target-picker__glossary-add-indicator" aria-hidden="true">+</span>
          </li>
        </ul>
      </div>
    </section>
    <div class="target-picker__filters">
      <div class="glossary-form-field">
        <label :for="`${id}-search`">Search target {{ concept }}s</label>
        <input
          :id="`${id}-search`"
          ref="input"
          v-model="query"
          class="glossary-form-control"
          type="search"
          autocomplete="off"
          :placeholder="`Search by ${concept} name`"
          :disabled="disabled"
        />
      </div>
    </div>

    <p class="target-picker__status" role="status" aria-live="polite">
      <template v-if="searching">Searching…</template>
      <template v-else-if="searchError" />
      <template v-else>
        {{ results.length }} {{ concept }}{{ results.length === 1 ? '' : 's' }} shown
      </template>
    </p>
    <RetryNotice
      v-if="searchError || retrying"
      :message="`${businessLayer ? 'Concepts' : 'Business terms'} could not be searched. Your query and ${container} scope are kept.`"
      :pending="searching"
      :disabled="disabled"
      @retry="retrySearch"
    />
    <p
      v-if="!searching && !searchError && hasSearched && !results.length"
      class="target-picker__message"
    >
      No {{ businessLayer ? 'concepts' : 'business terms' }} found in the selected {{ containers }}.
      Try another search term.
    </p>
    <ul v-if="results.length" class="target-picker__results">
      <li v-for="term in results" :key="term.id">
        <label
          class="target-picker__option"
          :class="{ 'target-picker__option--selected': modelValue?.id === term.id }"
        >
          <input
            type="radio"
            :name="`${id}-target`"
            :value="term.id"
            :checked="modelValue?.id === term.id"
            :aria-label="`Select ${term.name} from ${glossaryName(term.glossary_id)}`"
            @change="emit('update:modelValue', term)"
          />
          <span class="target-picker__text">
            <span class="target-picker__term-heading">
              <strong class="target-picker__title">
                <EntityIcon :entity-type="term.kind ?? 'business_term'" size="xs" />
                <span>{{ term.name }}</span>
              </strong>
              <span class="target-picker__term-status">
                {{ term.status === 'published' ? 'Published' : 'Draft' }}
              </span>
            </span>
            <span class="target-picker__glossary"
              >{{ ENTITY_VISUALS[term.kind ?? 'business_term'].label }} ·
              {{ glossaryName(term.glossary_id) }}</span
            >
            <span class="target-picker__definition">{{ snippet(term.definition) }}</span>
          </span>
        </label>
      </li>
    </ul>
  </fieldset>
</template>

<style scoped>
.target-picker {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.target-picker legend {
  padding: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.target-picker__filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}
.target-picker__scope {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.target-picker__scope-heading h4 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.target-picker__scope-heading p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.target-picker__scope-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}
.target-picker__scope-chip {
  display: inline-flex;
  max-width: 100%;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
}
.target-picker__scope-name {
  min-width: 0;
  overflow: hidden;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.target-picker__current {
  flex: 0 0 auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.target-picker__remove-glossary {
  display: grid;
  width: 1.5rem;
  height: 1.5rem;
  flex: 0 0 auto;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.target-picker__remove-glossary:hover {
  background: var(--bg-hover);
}
.target-picker__remove-glossary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.target-picker__add-glossary {
  flex: 0 0 auto;
}
.target-picker__glossary-selector {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.target-picker__glossary-selector > label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.target-picker__glossary-status,
.target-picker__message {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.target-picker__glossary-options {
  display: grid;
  max-height: 16rem;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}
.target-picker__glossary-options li {
  display: grid;
  min-width: 0;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-sm);
  color: var(--fg-secondary);
  cursor: pointer;
}
.target-picker__glossary-options li strong {
  color: var(--fg-primary);
}
.target-picker__glossary-options li:focus,
.target-picker__glossary-option--active,
.target-picker__glossary-options li:hover {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  background: var(--bg-subtle);
}
.target-picker__glossary-option-copy {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.target-picker__glossary-description {
  display: -webkit-box;
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.target-picker__glossary-add-indicator {
  color: var(--action-bg);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.target-picker__option:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.target-picker__status {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.target-picker__error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
.target-picker__results {
  display: grid;
  max-height: 22rem;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}
.target-picker__results li {
  min-width: 0;
}
.target-picker__option {
  display: flex;
  min-height: 4rem;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  cursor: pointer;
  transition:
    background var(--motion),
    border-color var(--motion);
}
.target-picker__option:hover {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}
.target-picker__option--selected {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
}
.target-picker__option input {
  flex: 0 0 auto;
  margin: var(--space-1) 0 0;
  accent-color: var(--action-bg);
}
.target-picker__text {
  display: grid;
  align-content: start;
  min-width: 0;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-1);
}
.target-picker__term-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.target-picker__title {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  line-height: var(--line-height-heading);
}
.target-picker__term-status {
  flex: 0 0 auto;
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.target-picker__title span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.target-picker__glossary {
  width: fit-content;
  max-width: 100%;
  padding: 0 var(--space-2);
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-body);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.target-picker__definition {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .target-picker__filters {
    grid-template-columns: minmax(0, 1fr);
  }
  .target-picker__scope-chip {
    max-width: 100%;
  }
  .target-picker__option {
    gap: var(--space-2);
    padding-inline: var(--space-2);
  }
}
</style>
