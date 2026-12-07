<script setup lang="ts">
import { ArrowRight } from '@lucide/vue';
import { listLogicalEntities } from '../../services/logicalDataModels';
import type { LogicalEntityBrowseItem } from '../../services/generated/logical_entity_browse_item';
import LogicalModelWorkspace from './LogicalModelWorkspace.vue';
import { useLogicalBrowse } from './useLogicalBrowse';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

const props = defineProps<{ modelId: number }>();
const route = `logical-data-models/${props.modelId}/entities`;
const { page, pageSize, searchText, offset, loading, error, load, clearSearch, changePage } =
  useLogicalBrowse(route, (options, signal) => listLogicalEntities(props.modelId, options, signal));
const identifierExplanation =
  'Counts of published Attributes marked as primary or foreign identifiers, not numbers of keys. An Attribute marked as both contributes to both counts.';
function attributesLink(entityId: number) {
  return `#logical-data-models/${props.modelId}/attributes?entity=${entityId}`;
}
function identifiers(entity: LogicalEntityBrowseItem) {
  const primary = entity.primary_identifier_attribute_count;
  const foreign = entity.foreign_identifier_attribute_count;
  // Missing legacy counts stay unknown; zero is reserved for a measured empty set.
  if (primary == null || foreign == null) return 'Unavailable';
  return (
    [primary ? `${primary} primary` : '', foreign ? `${foreign} foreign` : '']
      .filter(Boolean)
      .join(' · ') || '—'
  );
}
</script>

<template>
  <LogicalModelWorkspace
    class="logical-entities"
    :model-id="modelId"
    :model="page?.model ?? null"
    active="entities"
    title-id="logical-entities-title"
  >
    <section class="logical-entities__content" aria-label="Logical Entities" :aria-busy="loading">
      <header class="logical-entities__heading">
        <h2>
          Entities
          <template v-if="page && !loading && !error">
            ({{ page.total.toLocaleString() }})</template
          >
        </h2>
        <p>
          Browse the entities in this logical data model. Select an entity to view its attributes.
        </p>
      </header>
      <div class="logical-entities__search">
        <MarketplaceSearchField
          id="logical-entities-search"
          v-model="searchText"
          label="Search entities"
          placeholder="Search entities"
          :max-length="255"
          compact
        />
        <button
          v-if="searchText"
          type="button"
          class="logical-entities__reset"
          @click="clearSearch"
        >
          Clear search
        </button>
        <span v-if="page && !loading && !error"
          >{{ page.total.toLocaleString() }} {{ page.total === 1 ? 'entity' : 'entities' }}</span
        >
      </div>
      <p v-if="loading" class="logical-entities__state" role="status">Loading entities…</p>
      <div v-else-if="error" class="logical-entities__state" role="alert">
        <p>{{ error }}</p>
        <button type="button" @click="load">Retry</button>
      </div>
      <template v-else-if="page">
        <div v-if="!page.items.length" class="logical-entities__state" role="status">
          <h3>{{ searchText.trim() ? 'No matching entities' : 'No entities yet' }}</h3>
          <p>
            {{
              searchText.trim()
                ? 'Try another search or clear the search.'
                : 'This model has no published entities.'
            }}
          </p>
          <button v-if="searchText" type="button" @click="clearSearch">Clear search</button>
          <p>0 entities</p>
        </div>
        <MarketplaceTableSurface v-else label="Logical Entity results">
          <colgroup>
            <col class="logical-entities__entity-column" />
            <col class="logical-entities__definition-column" />
            <col class="logical-entities__count-column" />
            <col class="logical-entities__identifiers-column" />
            <col class="logical-entities__action-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Entity</th>
              <th scope="col">Definition</th>
              <th scope="col">Attributes</th>
              <th scope="col">
                <abbr
                  :title="identifierExplanation"
                  aria-describedby="logical-identifier-help"
                  tabindex="0"
                  >Identifiers</abbr
                >
              </th>
              <th scope="col"><span class="sr-only">View attributes</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="entity in page.items" :key="entity.id">
              <td>
                <div class="logical-entities__entity">
                  <EntityIcon entity-type="logical_entity" size="sm" variant="plain" />
                  <div>
                    <a
                      class="logical-entities__name"
                      :href="`#logical-data-models/${modelId}/entities/${entity.id}`"
                      >{{ entity.name }}</a
                    >
                    <span v-if="entity.code" class="logical-entities__code">{{ entity.code }}</span>
                  </div>
                </div>
              </td>
              <td>
                <span
                  class="logical-entities__definition"
                  :title="entity.definition ?? undefined"
                  >{{ entity.definition || '—' }}</span
                >
              </td>
              <td>
                {{
                  entity.attribute_count == null
                    ? 'Unavailable'
                    : entity.attribute_count.toLocaleString()
                }}
              </td>
              <td :title="identifierExplanation">{{ identifiers(entity) }}</td>
              <td>
                <a
                  class="logical-entities__action"
                  :href="attributesLink(entity.id)"
                  :aria-label="`View attributes for ${entity.name}`"
                >
                  View attributes <ArrowRight :size="16" aria-hidden="true" />
                </a>
                <a
                  class="logical-entities__action"
                  :href="`#logical-data-models/${modelId}/explorer?entity=${entity.id}`"
                  :aria-label="`Explore ${entity.name}`"
                  >Data Explorer</a
                >
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <p id="logical-identifier-help" class="sr-only">{{ identifierExplanation }}</p>
        <TechnicalMetadataPagination
          v-if="page.items.length"
          :class="{ 'logical-entities__pagination--single': page.total <= pageSize }"
          :offset="offset"
          :count="page.items.length"
          :total="page.total"
          :page-size="pageSize"
          singular="entity"
          plural="entities"
          :loading="loading"
          @page="changePage"
        />
      </template>
    </section>
  </LogicalModelWorkspace>
</template>

<style scoped>
.logical-entities__content {
  min-width: 0;
  padding: var(--space-4);
}
.logical-entities__heading h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  line-height: 1.3;
}
.logical-entities__heading p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-entities__search {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-block: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-entities__search :deep(.domain-search) {
  width: min(100%, 28rem);
  min-height: var(--space-6);
}
.logical-entities__search :deep(input) {
  min-height: var(--space-5);
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
}
.logical-entities__search > span {
  margin-left: auto;
}
.logical-entities__reset {
  padding: var(--space-1);
  background: transparent;
  color: var(--brand-navigation-text);
  font-size: var(--font-size-caption);
}
.logical-entities__state {
  padding: var(--space-7) var(--space-3);
  text-align: center;
  color: var(--fg-secondary);
}
.logical-entities__entity-column {
  width: 23%;
}
.logical-entities__definition-column {
  width: 33%;
}
.logical-entities__count-column {
  width: 11%;
}
.logical-entities__identifiers-column {
  width: 17%;
}
.logical-entities__action-column {
  width: 16%;
}
.logical-entities :deep(.marketplace-table th) {
  height: auto;
  background: color-mix(
    in srgb,
    var(--entity-logical-data-model-background) 50%,
    var(--bg-surface)
  );
  color: var(--fg-primary);
}
.logical-entities :deep(.marketplace-table th),
.logical-entities :deep(.marketplace-table td) {
  padding: var(--space-2) var(--space-4);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.logical-entities :deep(.marketplace-table td) {
  padding-block: var(--space-1);
  color: var(--fg-secondary);
}
.logical-entities :deep(.marketplace-table-scroll) {
  border-radius: var(--radius-md);
}
.logical-entities__entity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  line-height: var(--line-height-page-title);
}
.logical-entities__entity > :first-child {
  flex-shrink: 0;
}
.logical-entities__name {
  color: var(--brand-navigation-text);
  font-size: var(--font-size-small);
  font-weight: 700;
}
.logical-entities__code {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  letter-spacing: 0.04em;
}
.logical-entities__definition {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.logical-entities__action {
  /* Entity navigation follows the shared workspace link palette in both themes. */
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-1);
  width: 100%;
  color: var(--link-color);
  font-weight: 700;
  white-space: nowrap;
}
.logical-entities__action + .logical-entities__action {
  margin-block-start: var(--space-2);
}
.logical-entities__action:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.logical-entities abbr {
  cursor: help;
  text-decoration: underline dotted;
  text-underline-offset: var(--space-1);
}
.logical-entities :deep(.metadata-pagination) {
  min-height: 0;
  padding: var(--space-3) 0 0;
}
.logical-entities :deep(.logical-entities__pagination--single nav) {
  display: none;
}
.logical-entities a:focus-visible,
.logical-entities abbr:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>
