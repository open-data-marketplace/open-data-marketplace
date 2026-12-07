<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { ExternalLink, Info } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import {
  createBusinessReference,
  getCollectionReferenceTargets,
  getReferenceTargets,
  importCollectionReferences,
  type BusinessReferenceTarget,
  type CollectionReferenceImportResult,
} from '../../services/businessReferences';
import type { BusinessTerm } from '../../services/businessTerms';
import type { Glossary } from '../../services/glossaries';
import TagDialogShell from '../tags/TagDialogShell.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { entityVisualTokens } from '../shared/entityVisuals';

const props = defineProps<{ term?: BusinessTerm; glossary: Glossary; domainName?: string }>();
const emit = defineEmits<{
  close: [];
  created: [reference: BusinessTerm, target: BusinessReferenceTarget];
  collectionImported: [result: CollectionReferenceImportResult, target: BusinessReferenceTarget];
}>();
const searchId = useId();
const search = ref('');
const targets = ref<BusinessReferenceTarget[]>([]);
const total = ref(0);
const offset = ref(0);
const selected = ref<BusinessReferenceTarget | null>(null);
const loading = ref(true);
const saving = ref(false);
const error = ref('');
const loadError = ref('');
const kind = computed(() =>
  props.term?.kind === 'business_object' ? 'Business Object' : 'Business Attribute',
);
const title = computed(() =>
  props.term ? 'Create virtual reference' : 'Import as virtual references',
);
const description = computed(() =>
  props.term
    ? `Make this ${kind.value.toLowerCase()} available in another glossary as a virtual reference. The definition and governance remain in this glossary.`
    : 'Import all readable, current, non-archived Business Objects and Business Attributes from this Collection. Definitions and governance remain in their authoritative Collections.',
);
const colors = entityVisualTokens('business_attribute');
let controller: AbortController | undefined;
let sequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;

async function load() {
  // Only the latest search may replace this page's eligible destinations.
  controller?.abort();
  const active = new AbortController();
  controller = active;
  const current = ++sequence;
  loading.value = true;
  loadError.value = '';
  try {
    const page = await (props.term ? getReferenceTargets : getCollectionReferenceTargets)(
      props.term?.id ?? props.glossary.id,
      search.value,
      offset.value,
      active.signal,
    );
    if (current !== sequence) return;
    targets.value = page.items;
    total.value = page.total;
    if (selected.value && !page.items.some((item) => item.id === selected.value?.id))
      selected.value = null;
  } catch (caught) {
    if (current === sequence && !active.signal.aborted)
      loadError.value = caught instanceof Error ? caught.message : 'Unable to load glossaries.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
function paginate(next: number) {
  selected.value = null;
  offset.value = next;
  void load();
}
async function save() {
  // A stale destination is revalidated by the creation API, including concurrent imports.
  const target = selected.value;
  if (!target || saving.value || loading.value || loadError.value) return;
  saving.value = true;
  error.value = '';
  try {
    if (props.term) {
      const reference = await createBusinessReference(props.term.id, target.id);
      if (!disposed) emit('created', reference, target);
    } else {
      const result = await importCollectionReferences(props.glossary.id, target.id);
      if (!disposed) emit('collectionImported', result, target);
    }
  } catch (caught) {
    if (disposed) return;
    error.value =
      caught instanceof Error ? caught.message : 'Unable to create the virtual reference.';
    if (caught instanceof ApiError && [403, 404, 409].includes(caught.status)) {
      selected.value = null;
      offset.value = 0;
      await load();
    }
  } finally {
    saving.value = false;
  }
}
watch(search, () => {
  // Invalidate immediately so old results cannot be imported during the debounce interval.
  clearTimeout(timer);
  controller?.abort();
  ++sequence;
  loading.value = true;
  selected.value = null;
  offset.value = 0;
  timer = setTimeout(() => void load(), 250);
});
onMounted(load);
onBeforeUnmount(() => {
  disposed = true;
  ++sequence;
  clearTimeout(timer);
  controller?.abort();
});
</script>

<template>
  <TagDialogShell
    class="virtual-reference-dialog"
    :style="{ '--reference-color': colors.color, '--reference-background': colors.background }"
    :title="title"
    :description="description"
    :busy="saving"
    wide
    @keydown.esc.prevent.stop="!saving && emit('close')"
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="reference-heading">
        <span class="reference-icon"><ExternalLink aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">{{ title }}</h2>
          <p :id="`${titleId}-description`">
            {{ description }}
          </p>
        </div>
      </div>
    </template>
    <div class="reference-summary">
      <Info aria-hidden="true" />
      <div>
        <strong>{{ term?.name ?? glossary.name }}</strong>
        <p>
          {{ term ? `${kind} · ${glossary.name}` : 'All Objects & Attributes'
          }}{{ domainName ? ` (${domainName})` : '' }}
        </p>
      </div>
    </div>
    <p v-if="error" class="tag-error" role="alert">{{ error }}</p>
    <section class="reference-selection" :aria-labelledby="`${searchId}-heading`">
      <h3 :id="`${searchId}-heading`">
        {{ term ? 'Select target glossary' : 'Select target Collection' }}
      </h3>
      <p class="tag-message">
        {{
          term
            ? 'Choose a glossary you can manage. The definition and governance remain in the source glossary.'
            : 'Choose a Collection you can manage. Existing references and their local definitions are preserved. Relationships and mappings are not copied.'
        }}
      </p>
      <MarketplaceSearchField
        :id="searchId"
        v-model="search"
        :label="term ? 'Search glossaries by name' : 'Search Collections by name'"
        :placeholder="term ? 'Search glossaries by name...' : 'Search Collections by name...'"
        :max-length="255"
        :disabled="saving"
        compact
      />
      <div class="reference-results" :aria-busy="loading">
        <p v-if="loading" class="reference-state" role="status">
          Loading eligible {{ term ? 'glossaries' : 'Collections' }}...
        </p>
        <div v-else-if="loadError" class="reference-state">
          <p class="tag-error" role="alert">{{ loadError }}</p>
          <button type="button" class="tag-button" @click="load">Retry</button>
        </div>
        <p v-else-if="!targets.length" class="reference-state" role="status">
          {{
            search.trim()
              ? term
                ? 'No glossaries match your search.'
                : 'No Collections match your search.'
              : term
                ? 'No eligible glossaries are available for this virtual reference.'
                : 'No eligible Collections are available for this import.'
          }}
        </p>
        <table v-else class="reference-table">
          <caption class="sr-only">
            {{
              term
                ? 'Eligible target glossaries. Select one glossary.'
                : 'Eligible target Collections. Select one Collection.'
            }}
          </caption>
          <thead>
            <tr>
              <th scope="col"><span class="sr-only">Select</span></th>
              <th scope="col">Name</th>
              <th scope="col">Domain</th>
              <th scope="col">Owner</th>
              <th scope="col">Visibility</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="target in targets"
              :key="target.id"
              :class="{ 'is-selected': selected?.id === target.id }"
              @click="!saving && (selected = target)"
            >
              <td>
                <input
                  :id="`${searchId}-${target.id}`"
                  type="radio"
                  :name="searchId"
                  :aria-label="`Select ${target.name}`"
                  :checked="selected?.id === target.id"
                  :disabled="saving"
                  @change="selected = target"
                />
              </td>
              <th scope="row">
                <label :for="`${searchId}-${target.id}`"
                  ><EntityIcon entity-type="business_layer" size="xs" variant="soft" />{{
                    target.name
                  }}</label
                >
              </th>
              <td>{{ target.domain_name }}</td>
              <td>{{ target.owner_name }}</td>
              <td>{{ target.visibility === 'public' ? 'Public' : 'Restricted' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav
        v-if="total > 7"
        class="tag-pagination"
        :aria-label="term ? 'Target glossary pages' : 'Target Collection pages'"
      >
        <button
          type="button"
          class="tag-button"
          :disabled="loading || saving || offset === 0"
          @click="paginate(offset - 7)"
        >
          Previous
        </button>
        <span>{{ offset + 1 }}–{{ Math.min(offset + 7, total) }} of {{ total }}</span>
        <button
          type="button"
          class="tag-button"
          :disabled="loading || saving || offset + 7 >= total"
          @click="paginate(offset + 7)"
        >
          Next
        </button>
      </nav>
    </section>
    <template #footer>
      <p class="reference-note">
        <Info aria-hidden="true" />{{
          term
            ? 'The source and already imported glossaries are hidden.'
            : 'The source and fully adopted Collections are hidden. Existing concepts are skipped.'
        }}
      </p>
      <button type="button" class="tag-button" :disabled="saving" @click="emit('close')">
        Cancel
      </button>
      <button
        type="button"
        class="tag-button virtual-reference-import"
        :disabled="!selected || loading || saving || !!loadError"
        @click="save"
      >
        {{ saving ? 'Importing...' : 'Import' }}
      </button>
    </template>
  </TagDialogShell>
</template>

<style scoped>
.virtual-reference-dialog {
  --focus-ring: var(--reference-color);
  max-width: var(--tag-table-width);
}
.reference-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
}
.reference-heading h2 {
  font-size: var(--font-size-card-title);
}
.reference-icon {
  display: inline-flex;
  flex: none;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--reference-background);
  color: var(--reference-color);
}
.reference-icon svg {
  width: var(--space-6);
  height: var(--space-6);
}
.reference-summary {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--reference-background);
  font-size: var(--font-size-small);
}
.reference-summary > svg {
  flex: none;
  color: var(--reference-color);
}
.reference-summary p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.reference-selection {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}
.reference-selection h3 {
  margin: 0;
  font-size: var(--font-size-body);
}
.reference-results {
  min-height: var(--space-9);
  overflow-x: auto;
}
.reference-state {
  min-height: var(--tag-list-height);
  margin: 0;
  padding: var(--space-5);
  color: var(--fg-secondary);
}
.reference-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--font-size-caption);
}
.reference-table th,
.reference-table td {
  padding: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: left;
}
.reference-table thead {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.reference-table tbody tr {
  cursor: pointer;
}
.reference-table tbody th,
.reference-table tbody td {
  padding-block: var(--space-1);
}
.reference-table tbody tr:hover,
.reference-table .is-selected {
  background: var(--reference-background);
}
.reference-table input[type='radio'] {
  accent-color: var(--reference-color);
}
.reference-table label {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.reference-note {
  display: flex;
  flex: 1;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.reference-note svg {
  flex: none;
  width: var(--space-4);
  height: var(--space-4);
}
.virtual-reference-import {
  background: var(--green-700);
  border-color: var(--green-700);
  color: var(--neutral-000);
}
.virtual-reference-import:hover:not(:disabled) {
  background: var(--green-800);
}
.virtual-reference-import:disabled {
  background: var(--bg-subtle);
  border-color: var(--border-default);
  color: var(--fg-secondary);
}
@media (max-width: 600px) {
  .reference-note {
    flex-basis: 100%;
  }
  .reference-table {
    min-width: var(--tag-dialog-width);
  }
}
</style>
