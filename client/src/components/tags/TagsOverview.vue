<script setup lang="ts">
import { tagDisplayName } from './tagPresentation';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowDown, ArrowUp, ChevronRight } from '@lucide/vue';
import { lazyComponent } from '../shared/lazyComponent';
import { listTagOverview } from '../../services/tags';
import type { TagOverviewItem } from '../../services/generated/tag_overview_item';
import type { TagOverviewQuery } from '../../services/generated/tag_overview_query';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import TagPill from './TagPill.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import type { User } from '../../services/auth';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

const ManageTagsDialog = lazyComponent(() => import('./ManageTagsDialog.vue'));
const managingTags = ref(false);
defineProps<{ currentUser?: User }>();

type Sort = NonNullable<TagOverviewQuery['sort']>;

const tags = ref<TagOverviewItem[]>([]);
const search = ref('');
const sort = ref<Sort>('name');
const columns = [
  { key: 'name', label: 'Tag' },
  { key: 'asset_count', label: 'Tagged assets' },
] as const;
const formatCount = new Intl.NumberFormat();
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const pageSize = 20;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;

async function load(page = 1) {
  // The API selects the definitions the reader is allowed to browse.
  clearTimeout(searchTimer);
  controller?.abort();
  controller = new AbortController();
  const request = controller;
  offset.value = (page - 1) * pageSize;
  loading.value = true;
  error.value = '';
  try {
    const result = await listTagOverview(
      { search: search.value.trim(), sort: sort.value, offset: offset.value, limit: pageSize },
      request.signal,
    );
    if (!request.signal.aborted) {
      tags.value = result.items;
      total.value = result.total;
    }
  } catch (caught) {
    if (!request.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Tags could not be loaded.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}

function closeManagement() {
  // Refresh colors and lifecycle badges after the administrator returns from editing.
  managingTags.value = false;
  void load();
}

function sortBy(key: 'name' | 'asset_count') {
  // Put the most-used tags first on the initial asset-count sort.
  sort.value =
    sort.value === key
      ? `-${key}`
      : sort.value === `-${key}` || key === 'name'
        ? key
        : '-asset_count';
  void load();
}

function sortDirection(key: string) {
  // Convey the active direction through both an arrow and the column header semantics.
  return sort.value === key ? 'ascending' : sort.value === `-${key}` ? 'descending' : undefined;
}

watch(search, () => {
  // Cancel stale results immediately while the reader is still typing.
  controller?.abort();
  clearTimeout(searchTimer);
  loading.value = true;
  error.value = '';
  searchTimer = setTimeout(() => void load(), 250);
});
onMounted(() => load());
onBeforeUnmount(() => {
  controller?.abort();
  clearTimeout(searchTimer);
});
</script>

<template>
  <MarketplacePage
    as="section"
    class="tags-overview"
    hero-family="tag"
    background="image"
    title-id="tags-overview-title"
    hero-class="tags-overview__hero"
    breadcrumb-route="tags"
    title="Tags"
    description="Explore shared labels and discover related content across Marketplace."
    action-scope="page"
    show-brand-statement
  >
    <template v-if="currentUser?.role === 'admin'" #actions>
      <button type="button" class="button button-secondary" @click="managingTags = true">
        Manage tags
      </button>
    </template>

    <div class="tags-overview__content">
      <section class="tags-overview__panel" aria-labelledby="all-tags-title" :aria-busy="loading">
        <header class="tags-overview__toolbar">
          <h2 id="all-tags-title">
            All tags <span v-if="!loading && !error">{{ formatCount.format(total) }}</span>
          </h2>
          <MarketplaceSearchField
            id="tags-overview-search"
            v-model="search"
            label="Search tags or descriptions"
            placeholder="Search tags or descriptions…"
            :max-length="255"
            compact
          />
        </header>
        <p v-if="loading" role="status" :class="tags.length ? 'sr-only' : 'tags-overview__state'">
          Loading tags…
        </p>
        <p v-else-if="error" role="alert" class="tags-overview__state tags-overview__error">
          {{ error }}
          <button type="button" class="tags-overview__retry" @click="load(offset / pageSize + 1)">
            Retry tags
          </button>
        </p>
        <p
          v-else-if="!tags.length"
          role="status"
          class="tags-overview__state marketplace-empty-row"
        >
          <span class="marketplace-empty-message">{{
            search.trim()
              ? 'No tags match your search.'
              : currentUser?.role === 'admin'
                ? 'No tags yet. Tags appear here once they are added to the Marketplace.'
                : 'No active tags yet. Tags appear here once they are added to the Marketplace.'
          }}</span>
          <button v-if="search.trim()" class="text-link" type="button" @click="search = ''">
            Clear search
          </button>
          <button
            v-else-if="currentUser?.role === 'admin'"
            class="text-link"
            type="button"
            @click="managingTags = true"
          >
            Open tag management
          </button>
        </p>
        <template v-if="tags.length && !error">
          <MarketplaceTableSurface label="Tags catalogue" class="tags-overview__table" compact>
            <thead role="rowgroup">
              <tr role="row">
                <template v-for="column in columns" :key="column.key">
                  <th
                    scope="col"
                    role="columnheader"
                    :aria-sort="sortDirection(column.key)"
                    :class="column.key === 'name' ? 'tag-column--name' : 'tag-column--asset-count'"
                  >
                    <button type="button" @click="sortBy(column.key)">
                      {{ column.label }}
                      <ArrowUp
                        v-if="sortDirection(column.key) === 'ascending'"
                        :size="14"
                        aria-hidden="true"
                      />
                      <ArrowDown
                        v-else-if="sortDirection(column.key) === 'descending'"
                        :size="14"
                        aria-hidden="true"
                      />
                    </button>
                  </th>
                  <template v-if="column.key === 'name'">
                    <th scope="col" role="columnheader" class="tag-column--description">
                      Description
                    </th>
                    <th scope="col" role="columnheader" class="tag-column--status">Status</th>
                  </template>
                </template>
                <th scope="col" role="columnheader" class="tag-column--open">
                  <span class="sr-only">Open tag</span>
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              <tr v-for="tag in tags" :key="tag.id" role="row">
                <td role="cell">
                  <!-- Keep the configured label color distinct from its lifecycle status. -->
                  <TagPill
                    :tag="{ ...tag, name: tag.name.replace(/_/g, ' ') }"
                    linked
                    show-color-swatch
                  />
                </td>
                <td role="cell" class="tag-column--description tags-overview__description">
                  <span v-if="tag.description?.trim()">{{ tag.description.trim() }}</span>
                  <span v-else class="tags-overview__no-description">—</span>
                </td>
                <td role="cell" class="tag-column--status">
                  <MarketplaceStatusBadge
                    :label="tag.is_active ? 'Active' : 'Inactive'"
                    :tone="tag.is_active ? 'success' : 'neutral'"
                  />
                </td>
                <td role="cell" class="tag-column--asset-count">
                  {{ formatCount.format(tag.asset_count) }}
                </td>
                <td role="cell" class="tag-column--open">
                  <a
                    :href="`#tags/${tag.id}`"
                    :aria-label="`Open tag: ${tagDisplayName(tag.name.replace(/_/g, ' '))}`"
                    tabindex="-1"
                    ><ChevronRight :size="16" aria-hidden="true"
                  /></a>
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>
          <TechnicalMetadataPagination
            v-if="total > pageSize"
            :offset="offset"
            :count="tags.length"
            :total="total"
            :page-size="pageSize"
            singular="tag"
            plural="tags"
            :loading="loading"
            @page="load"
          />
        </template>
      </section></div
  ></MarketplacePage>
  <ManageTagsDialog v-if="managingTags" @close="closeManagement" />
</template>

<style scoped>
.tags-overview__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.tags-overview__content {
  padding-bottom: var(--space-8);
}
.tags-overview__panel {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.tags-overview__toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-5);
}
.tags-overview__toolbar h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.tags-overview__toolbar h2 span {
  margin-inline-start: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: normal;
}
.tags-overview__toolbar :deep(.domain-search) {
  width: min(100%, 19rem);
}
.tags-overview__table {
  border: 0;
  border-top: var(--border-width) solid var(--border-subtle);
  border-radius: 0 0 var(--radius-card) var(--radius-card);
}
.tags-overview__table :deep(table) {
  min-width: 0;
}
.tags-overview__table :deep(th) {
  height: var(--form-control-height);
  background: var(--bg-subtle);
}
.tags-overview__table :deep(td) {
  height: var(--form-control-height);
}
.tags-overview__table :deep(a) {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.tags-overview__table :deep(a:hover) {
  text-decoration: underline;
}
.tags-overview__table th button,
.tags-overview__retry {
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
}
.tags-overview__table :deep(a:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.tags-overview__table th button svg,
.tag-column--open svg {
  vertical-align: middle;
}
.tags-overview__description,
.tags-overview__state {
  color: var(--fg-secondary);
}
.tags-overview__state {
  margin: 0;
  border-top: var(--border-width) solid var(--border-subtle);
}
.tags-overview__state:where(:not(.marketplace-empty-row)) {
  padding: var(--space-4) var(--space-5);
}
.tag-column--name {
  width: 25%;
}
.tag-column--status {
  width: 20%;
}
/* Inactive Tags use a quiet gray surface distinct from the green Active badge. */
.tag-column--status :deep(.marketplace-status-badge--neutral) {
  background: color-mix(in srgb, var(--bg-surface) 88%, var(--fg-secondary));
}
/* Keep pills distinct when the shared table highlights a row. */
.tags-overview__table tbody tr:hover :deep(.tag-pill) {
  background: color-mix(in srgb, var(--bg-subtle) 86%, var(--fg-secondary));
}
.tag-column--asset-count {
  width: 10rem;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
td.tag-column--asset-count {
  font-weight: var(--font-weight-semibold);
}
.tag-column--open {
  width: var(--space-8);
  text-align: center;
}
.tags-overview__error {
  color: var(--status-danger);
}
.tags-overview__retry {
  color: var(--link-color);
  text-decoration: underline;
}
@media (max-width: 640px) {
  /* Keep the tag, status and count in view, with descriptions below the row's main fields. */
  .tags-overview__table thead,
  .tags-overview__table tbody {
    display: block;
  }
  .tags-overview__table tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 4.5rem 4rem var(--space-7);
    align-items: center;
    border-bottom: var(--border-width) solid var(--border-subtle);
  }
  .tags-overview__table thead tr {
    background: var(--bg-subtle);
  }
  .tags-overview__table tbody tr:last-child {
    border-bottom: 0;
  }
  .tags-overview__table :deep(th),
  .tags-overview__table :deep(td) {
    display: grid;
    align-content: center;
    width: auto;
    height: auto;
    min-height: var(--form-control-height);
    padding-inline: var(--space-2);
    border-bottom: 0;
  }
  .tags-overview__table th:first-child {
    justify-content: start;
  }
  .tags-overview__table th.tag-column--description,
  .tags-overview__no-description {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .tags-overview__table td.tag-column--description {
    grid-area: 2 / 1 / 3 / -1;
    min-height: 0;
    padding-block: 0;
  }
  .tags-overview__description span:not(.tags-overview__no-description) {
    padding-block-end: var(--space-2);
  }
  .tags-overview__table :deep(.tag-pill),
  .tags-overview__table :deep(.marketplace-status-badge) {
    justify-self: start;
  }
}
</style>
