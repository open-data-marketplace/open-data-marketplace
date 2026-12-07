<script setup lang="ts">
import { computed, ref } from 'vue';
import { Tag } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import { listLogicalModelAttributes } from '../../services/logicalDataModels';
import type { LogicalIdentifierFilter } from '../../services/generated/logical_identifier_filter';
import LogicalModelWorkspace from './LogicalModelWorkspace.vue';
import LogicalEntityFilter from './LogicalEntityFilter.vue';
import LogicalIdentifierBadges from './LogicalIdentifierBadges.vue';
import { useLogicalBrowse } from './useLogicalBrowse';
import EntityIcon from '../shared/EntityIcon.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

const props = defineProps<{ modelId: number }>();
const entity = ref('');
const identifier = ref<LogicalIdentifierFilter>('all');
const identifiers: { value: LogicalIdentifierFilter; label: string }[] = [
  { value: 'all', label: 'Identifier: All' },
  { value: 'primary', label: 'Primary identifier' },
  { value: 'foreign', label: 'Foreign identifier' },
  { value: 'both', label: 'Primary and foreign identifier' },
  { value: 'none', label: 'No identifier' },
];
const {
  page,
  pageSize,
  searchText,
  offset,
  loading,
  error,
  load,
  clearSearch: resetFilters,
  changePage,
} = useLogicalBrowse(
  `logical-data-models/${props.modelId}/attributes`,
  async (options, signal) => {
    const entityId = entity.value ? Number(entity.value) : undefined;
    if (
      entity.value &&
      (!/^\d+$/.test(entity.value) || !Number.isSafeInteger(entityId) || !entityId || entityId < 1)
    )
      throw new ApiError('Invalid Entity filter.', 422);
    return listLogicalModelAttributes(
      props.modelId,
      { ...options, entityId, identifier: identifier.value },
      signal,
    );
  },
  {
    pageSize: 10,
    filters: { entity, identifier },
    rules: { identifier: { values: identifiers.map((item) => item.value) } },
  },
);
const hasFilters = computed(
  () => !!searchText.value || !!entity.value || identifier.value !== 'all',
);
</script>

<template>
  <LogicalModelWorkspace
    :model-id="modelId"
    :model="page?.model ?? null"
    active="attributes"
    title-id="logical-attributes-title"
  >
    <section class="logical-attributes" aria-label="Logical Attributes" :aria-busy="loading">
      <header class="logical-attributes__heading">
        <h2>
          Attributes<template v-if="page && !loading && !error">
            ({{ page.total.toLocaleString() }})</template
          >
        </h2>
        <p>Browse attributes across this logical data model, or filter by entity.</p>
      </header>
      <div class="logical-attributes__filters">
        <MarketplaceSearchField
          id="logical-attributes-search"
          v-model="searchText"
          label="Search attributes"
          placeholder="Search attributes"
          :max-length="255"
          compact
        />
        <LogicalEntityFilter
          v-model="entity"
          :model-id="modelId"
          :selected="page?.selected_entity ?? null"
        />
        <AppSelect
          id="logical-attribute-identifier"
          v-model="identifier"
          label="Identifier"
          :options="identifiers"
          size="compact"
          label-hidden
        />
        <button
          type="button"
          class="logical-attributes__reset"
          :disabled="!hasFilters"
          @click="resetFilters"
        >
          Reset
        </button>
      </div>
      <p v-if="loading" class="logical-attributes__state" role="status">Loading attributes…</p>
      <div v-else-if="error" class="logical-attributes__state" role="alert">
        <p>{{ error }}</p>
        <button type="button" @click="load">Retry</button>
        <button v-if="hasFilters" type="button" @click="resetFilters">Reset filters</button>
      </div>
      <template v-else-if="page">
        <div v-if="!page.items.length" class="logical-attributes__state" role="status">
          <h3>{{ hasFilters ? 'No matching attributes' : 'No attributes yet' }}</h3>
          <p>0 attributes</p>
          <button v-if="hasFilters" type="button" @click="resetFilters">Reset filters</button>
        </div>
        <MarketplaceTableSurface v-else label="Logical Attribute results">
          <colgroup>
            <col class="logical-attributes__attribute-column" />
            <col class="logical-attributes__entity-column" />
            <col class="logical-attributes__definition-column" />
            <col class="logical-attributes__type-column" />
            <col class="logical-attributes__identifier-column" />
            <col class="logical-attributes__mandatory-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Attribute</th>
              <th scope="col">Entity</th>
              <th scope="col">Definition</th>
              <th scope="col">Data type</th>
              <th scope="col">Identifier</th>
              <th scope="col">Mandatory</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="attribute in page.items" :key="attribute.id">
              <td>
                <div class="logical-attributes__identity">
                  <Tag class="logical-attributes__attribute-icon" aria-hidden="true" />
                  <div>
                    <a
                      class="logical-attributes__name"
                      :title="`View ${attribute.name} details`"
                      :href="`#logical-data-models/${modelId}/attributes/${attribute.id}`"
                      >{{ attribute.name }}</a
                    ><span v-if="attribute.code" class="logical-attributes__code">{{
                      attribute.code
                    }}</span>
                  </div>
                </div>
              </td>
              <td>
                <div class="logical-attributes__identity">
                  <EntityIcon entity-type="logical_entity" size="sm" />
                  <a
                    class="logical-attributes__entity"
                    :href="`#logical-data-models/${modelId}/entities/${attribute.entity.id}`"
                    :title="attribute.entity.code || undefined"
                    >{{ attribute.entity.name }}</a
                  >
                </div>
              </td>
              <td>
                <span
                  class="logical-attributes__definition"
                  :title="attribute.definition || undefined"
                  :tabindex="attribute.definition ? 0 : undefined"
                  >{{ attribute.definition || '—' }}</span
                >
              </td>
              <td class="logical-attributes__type">{{ attribute.display_type || '—' }}</td>
              <td>
                <LogicalIdentifierBadges
                  :primary="attribute.is_primary_identifier"
                  :foreign="attribute.is_foreign_identifier"
                />
              </td>
              <td>
                <span
                  :title="
                    attribute.is_functionally_mandatory == null
                      ? undefined
                      : `Functionally mandatory: ${attribute.is_functionally_mandatory ? 'Yes' : 'No'}`
                  "
                  >{{
                    attribute.is_mandatory === true
                      ? 'Yes'
                      : attribute.is_mandatory === false
                        ? 'No'
                        : '—'
                  }}</span
                >
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          v-if="page.items.length"
          :offset="offset"
          :count="page.items.length"
          :total="page.total"
          :page-size="pageSize"
          singular="attribute"
          plural="attributes"
          :loading="loading"
          @page="changePage"
        />
      </template>
      <footer class="logical-attributes__legend" aria-label="Identifier legend">
        <span><LogicalIdentifierBadges :primary="true" :foreign="false" /> Primary identifier</span>
        <span><LogicalIdentifierBadges :primary="false" :foreign="true" /> Foreign identifier</span>
      </footer>
    </section>
  </LogicalModelWorkspace>
</template>

<style scoped>
.logical-attributes {
  min-width: 0;
  padding: var(--space-4);
}
.logical-attributes__heading h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  line-height: 1.3;
}
.logical-attributes__heading p {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-attributes__filters {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr) minmax(0, 0.9fr) auto;
  align-items: center;
  gap: var(--space-3);
  margin-block: var(--space-3);
}
.logical-attributes__filters :deep(.domain-search),
.logical-attributes__filters :deep(.app-select__trigger) {
  min-height: var(--space-6);
  border-radius: var(--radius-sm);
}
.logical-attributes__filters :deep(.domain-search input) {
  min-height: var(--space-5);
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
}
.logical-attributes__filters :deep(.app-select__trigger) {
  height: auto;
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
}
.logical-attributes__reset {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-2);
  background: transparent;
  color: var(--brand-text);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.logical-attributes__reset:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.logical-attributes__attribute-column {
  width: 21%;
}
.logical-attributes__entity-column {
  width: 15%;
}
.logical-attributes__definition-column {
  width: 29%;
}
.logical-attributes__type-column {
  width: 14%;
}
.logical-attributes__identifier-column {
  width: 11%;
}
.logical-attributes__mandatory-column {
  width: 10%;
}
.logical-attributes :deep(.marketplace-table-scroll) {
  border-radius: var(--radius-md);
}
.logical-attributes :deep(.marketplace-table th) {
  height: auto;
  padding-block: var(--space-1);
  background: color-mix(
    in srgb,
    var(--entity-logical-data-model-background) 50%,
    var(--bg-surface)
  );
  color: var(--fg-primary);
}
.logical-attributes :deep(.marketplace-table th),
.logical-attributes :deep(.marketplace-table td) {
  padding-inline: var(--space-4);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.logical-attributes :deep(.marketplace-table td) {
  padding-block: var(--space-1);
  color: var(--fg-secondary);
}
.logical-attributes__identity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  line-height: 1;
}
.logical-attributes__attribute-icon {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  color: var(--entity-logical-data-model-color);
}
.logical-attributes__identity > div {
  min-width: 0;
}
.logical-attributes__name {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.logical-attributes__identity > :first-child {
  flex-shrink: 0;
}
.logical-attributes__name,
.logical-attributes__entity {
  color: var(--brand-navigation-text);
  font-size: var(--font-size-small);
  font-weight: 700;
}
.logical-attributes__code {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  letter-spacing: 0.04em;
}
.logical-attributes__definition {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
}
.logical-attributes__definition:focus {
  display: block;
  overflow: visible;
}
.logical-attributes__type {
  font-family: monospace;
}
.logical-attributes__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  margin-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-attributes__legend > span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.logical-attributes__state {
  padding: var(--space-7) var(--space-3);
  text-align: center;
  color: var(--fg-secondary);
}
.logical-attributes :deep(.metadata-pagination) {
  min-height: 0;
  padding: var(--space-2) 0 0;
}
.logical-attributes :deep(.metadata-pagination button) {
  min-width: var(--space-6);
  min-height: var(--space-6);
}
:global(:root[data-theme='dark'] .logical-attributes__reset:not(:disabled)) {
  color: var(--brand-text-dark);
}
.logical-attributes :deep(.metadata-page-current) {
  background: var(--entity-logical-data-model-primary);
  color: var(--neutral-000);
}
.logical-attributes :deep(.metadata-page-current:hover:not(:disabled)) {
  background: var(--entity-logical-data-model-primary);
  color: var(--neutral-000);
}
@media (width <= 900px) {
  .logical-attributes__filters {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}
@media (width <= 600px) {
  .logical-attributes__filters {
    grid-template-columns: minmax(0, 1fr);
  }
  .logical-attributes__reset {
    justify-self: start;
  }
}
</style>
