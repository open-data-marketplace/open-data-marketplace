<script setup lang="ts">
import '../shared/editor-form.css';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import { getGlossary, listGlossaries, type Glossary } from '../../services/glossaries';
import {
  listGlossaryRelationships,
  listRelationshipTypes,
  relationshipTypeVersions,
  type RelationshipDirection,
  type RelationshipFilters,
  type RelationshipPage,
  type RelationshipState,
  type RelationshipType,
} from '../../services/relationships';
import GlossaryEditorShell from '../business_glossary/GlossaryEditorShell.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import RelationshipStateBadge from './RelationshipStateBadge.vue';

const PAGE_SIZE = 25;

const props = defineProps<{ glossaryId: number; currentUser?: User }>();

const glossary = ref<Glossary | null>(null);
const glossaryNames = ref(new Map<number, string>());
const types = ref<RelationshipType[]>([]);
const page = ref<RelationshipPage | null>(null);
const loading = ref(true);
const error = ref('');
const subject = ref('');
const target = ref('');
const typeId = ref('');
const direction = ref<RelationshipDirection>('both');
const state = ref<RelationshipState | ''>('');
const offset = ref(0);
let timer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;

const glossaryName = (id: number) => glossaryNames.value.get(id) ?? 'Another glossary';
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Glossaries', href: '#glossary' },
  { label: glossary.value?.name ?? 'Glossary', href: `#glossary/${props.glossaryId}` },
  { label: 'Relationships' },
]);
const total = computed(() => page.value?.total ?? 0);
const rangeText = computed(() => {
  if (!page.value || !total.value) return 'No relationships found';
  return `Showing ${offset.value + 1}–${offset.value + page.value.items.length} of ${total.value}`;
});

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  const filters: RelationshipFilters = {
    direction: direction.value,
    state: state.value,
    relationshipTypeId: typeId.value ? Number(typeId.value) : null,
    subject: subject.value.trim(),
    target: target.value.trim(),
    offset: offset.value,
    limit: PAGE_SIZE,
  };
  try {
    const result = await listGlossaryRelationships(props.glossaryId, filters);
    if (current !== requestId) return;
    page.value = result;
  } catch (caught) {
    if (current !== requestId) return;
    page.value = null;
    error.value = caught instanceof Error ? caught.message : 'Relationships could not be loaded.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}

async function loadContext() {
  const [glossaryResult, glossaries, typeList] = await Promise.allSettled([
    getGlossary(props.glossaryId),
    listGlossaries(),
    listRelationshipTypes(props.glossaryId, true),
  ]);
  if (glossaryResult.status === 'fulfilled') glossary.value = glossaryResult.value;
  if (glossaries.status === 'fulfilled') {
    glossaryNames.value = new Map(glossaries.value.map((item) => [item.id, item.name]));
  }
  if (typeList.status === 'fulfilled') types.value = typeList.value;
  else error.value = 'Relationship types could not be refreshed. Reload this page to try again.';
}

function changePage(next: number) {
  offset.value = Math.max(0, next);
  void load();
}

function clearFilters() {
  subject.value = '';
  target.value = '';
  typeId.value = '';
  direction.value = 'both';
  state.value = '';
}

watch([subject, target], () => {
  clearTimeout(timer);
  timer = setTimeout(() => changePage(0), 300);
});
watch([typeId, direction, state], () => changePage(0));
watch(
  () => props.glossaryId,
  () => {
    void loadContext();
    changePage(0);
  },
  { immediate: true },
);
watch(() => relationshipTypeVersions.value[props.glossaryId], loadContext);
onBeforeUnmount(() => clearTimeout(timer));
</script>

<template>
  <GlossaryEditorShell
    hero-family="glossary"
    composition-pattern="workspace"
    sidebar-variant="compact"
    eyebrow="Glossary"
    title="Relationships"
    :description="glossary?.name ?? ''"
    title-id="glossary-relationships-title"
    :breadcrumb-items="breadcrumbItems"
    sidebar-label="Relationship overview help"
    glossary-hero
    brand-message="One language. Shared understanding."
    :show-brand-statement="true"
    :aria-busy="loading"
  >
    <section class="glossary-edit-card relationship-overview">
      <div class="glossary-edit-card__header">
        <h2>Relationship overview</h2>
        <p>
          Published relationships of this glossary, plus relationships from other glossaries that
          point into it. Relationships are authored on the subject term.
        </p>
      </div>

      <form
        class="relationship-overview__filters"
        role="search"
        aria-label="Filter relationships"
        @submit.prevent="changePage(0)"
      >
        <div class="glossary-form-field">
          <label for="relationship-filter-subject">Subject</label>
          <input
            id="relationship-filter-subject"
            v-model="subject"
            class="glossary-form-control"
            type="search"
            autocomplete="off"
            placeholder="Subject term name"
          />
        </div>
        <div class="glossary-form-field">
          <label for="relationship-filter-type">Predicate</label>
          <select id="relationship-filter-type" v-model="typeId" class="glossary-form-control">
            <option value="">All predicates</option>
            <option v-for="type in types" :key="type.id" :value="String(type.id)">
              {{ type.label }}{{ type.state === 'retired' ? ' (retired)' : '' }}
            </option>
          </select>
        </div>
        <div class="glossary-form-field">
          <label for="relationship-filter-target">Target</label>
          <input
            id="relationship-filter-target"
            v-model="target"
            class="glossary-form-control"
            type="search"
            autocomplete="off"
            placeholder="Target term name"
          />
        </div>
        <div class="glossary-form-field">
          <label for="relationship-filter-direction">Direction</label>
          <select
            id="relationship-filter-direction"
            v-model="direction"
            class="glossary-form-control"
          >
            <option value="both">Outgoing and incoming</option>
            <option value="outgoing">Outgoing (owned by this glossary)</option>
            <option value="incoming">Incoming (from other glossaries)</option>
          </select>
        </div>
        <div class="glossary-form-field">
          <label for="relationship-filter-state">Lifecycle state</label>
          <select id="relationship-filter-state" v-model="state" class="glossary-form-control">
            <option value="">Any state</option>
            <option value="published">Published</option>
            <option value="draft">Draft</option>
            <option value="retired">Retired</option>
          </select>
        </div>
        <div class="relationship-overview__clear">
          <button class="secondary-button" type="button" @click="clearFilters">
            Clear filters
          </button>
        </div>
      </form>

      <p class="glossary-form-message" role="status" aria-live="polite">
        {{ loading ? 'Loading relationships…' : rangeText }}
      </p>
      <p v-if="error" class="glossary-edit-error" role="alert">
        {{ error }}
      </p>

      <MarketplaceTableSurface v-if="page && page.items.length" label="Relationships table" compact>
        <caption class="sr-only">
          Relationships of
          {{
            glossary?.name ?? 'the glossary'
          }}
        </caption>
        <thead>
          <tr>
            <th scope="col">Subject</th>
            <th scope="col">Predicate</th>
            <th scope="col">Target</th>
            <th scope="col">Owning glossary</th>
            <th scope="col">State</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in page.items" :key="item.id">
            <td>
              <a :href="`#business-terms/${item.subject_term_id}`">{{ item.subject_name }}</a>
              <span class="relationship-overview__sub">{{
                glossaryName(item.subject_glossary_id)
              }}</span>
            </td>
            <td>{{ item.type_label }}</td>
            <td>
              <a :href="`#business-terms/${item.object_term_id}`">{{ item.object_name }}</a>
              <span class="relationship-overview__sub">{{
                glossaryName(item.object_glossary_id)
              }}</span>
            </td>
            <td>{{ glossaryName(item.owning_glossary_id) }}</td>
            <td><RelationshipStateBadge :relationship="item" /></td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>

      <nav
        v-if="total > PAGE_SIZE"
        class="relationship-overview__pagination"
        aria-label="Relationships pagination"
      >
        <button
          class="secondary-button"
          type="button"
          :disabled="offset === 0 || loading"
          @click="changePage(offset - PAGE_SIZE)"
        >
          Previous
        </button>
        <button
          class="secondary-button"
          type="button"
          :disabled="offset + PAGE_SIZE >= total || loading"
          @click="changePage(offset + PAGE_SIZE)"
        >
          Next
        </button>
      </nav>
    </section>

    <template #sidebar>
      <section class="glossary-edit-card">
        <div class="glossary-edit-card__header">
          <h2>Relationship types</h2>
          <p>Predicates available to this glossary's terms.</p>
        </div>
        <a :href="`#glossary/${glossaryId}/relationship-types`">Manage relationship types</a>
      </section>
    </template>
  </GlossaryEditorShell>
</template>

<style scoped>
.relationship-overview__filters {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
  align-items: end;
  gap: var(--space-4);
}
.relationship-overview__sub {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.relationship-overview__pagination {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
</style>
