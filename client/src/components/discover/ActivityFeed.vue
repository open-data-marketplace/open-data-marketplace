<script setup lang="ts">
import { computed } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import type { MarketplaceActivityFeedItem } from '../../services/marketplaceActivities';
import ActivityFeedItem from './ActivityFeedItem.vue';

type ActivityEventType = MarketplaceActivityFeedItem['event_type'];
type ActivityTypeFilter = 'all' | ActivityEventType;

const props = defineProps<{
  items: MarketplaceActivityFeedItem[];
  total: number;
  loading: boolean;
  error: string;
  search: string;
  activityType: ActivityTypeFilter;
  page: number;
  pageSize: number;
  totalPages: number;
  firstItem: number;
  lastItem: number;
  hasFilters: boolean;
}>();

const emit = defineEmits<{
  'update:search': [value: string];
  'update:activityType': [value: ActivityTypeFilter];
  'update:page': [value: number];
  retry: [];
  clearFilters: [];
  navigate: [route: string];
}>();

const activityTypes: { value: ActivityTypeFilter; label: string }[] = [
  { value: 'all', label: 'All activity types' },
  { value: 'view', label: 'Viewed' },
  { value: 'open', label: 'Opened' },
  { value: 'favorite', label: 'Added to favorites' },
  { value: 'search_click', label: 'Selected from search' },
  { value: 'update', label: 'Edited' },
  { value: 'delete', label: 'Deleted' },
];
const activityHeading = computed(
  () => `${props.total} ${props.total === 1 ? 'activity' : 'activities'}`,
);

function updateSearch(event: Event) {
  emit('update:search', (event.target as HTMLInputElement).value);
}
</script>

<template>
  <section class="activity-feed-card" aria-labelledby="activity-feed-title" :aria-busy="loading">
    <header class="activity-feed-header">
      <div>
        <h2 id="activity-feed-title">
          {{ activityHeading }}
        </h2>
        <p>Activity recorded in your marketplace account</p>
      </div>
      <div class="activity-feed-controls">
        <label class="activity-search">
          <MarketplaceIcon name="search" />
          <span class="sr-only">Search activities</span>
          <input
            type="search"
            :value="search"
            placeholder="Search activities..."
            autocomplete="off"
            @input="updateSearch"
          />
        </label>
        <AppSelect
          id="activity-type-filter"
          :model-value="activityType"
          class="activity-type-select"
          label="Activity type"
          :options="activityTypes"
          label-hidden
          size="compact"
          @update:model-value="emit('update:activityType', $event)"
        />
      </div>
    </header>

    <div v-if="error" class="activity-error" role="alert">
      <p>{{ error }}</p>
      <button class="button button-secondary" type="button" @click="emit('retry')">Retry</button>
    </div>
    <div
      v-else-if="loading"
      class="activity-skeleton-list"
      role="status"
      aria-label="Loading activity"
    >
      <div v-for="row in 4" :key="row" class="activity-skeleton-row" aria-hidden="true">
        <span class="activity-skeleton activity-skeleton--time" />
        <span class="activity-skeleton activity-skeleton--icon" />
        <span class="activity-skeleton activity-skeleton--body" />
      </div>
    </div>
    <div v-else-if="!items.length" class="activity-empty-state">
      <span class="activity-empty-state__icon" aria-hidden="true">
        <MarketplaceIcon name="clock" />
      </span>
      <h3>{{ hasFilters ? 'No matching activity' : 'No activity yet' }}</h3>
      <p v-if="hasFilters">Try changing your search or filters.</p>
      <p v-else>
        Your marketplace activity will appear here as you discover or change catalogue records.
      </p>
      <button
        v-if="hasFilters"
        class="button button-secondary"
        type="button"
        @click="emit('clearFilters')"
      >
        Clear filters
      </button>
      <a v-else class="button" href="#products" @click.prevent="emit('navigate', 'products')">
        Explore data products
        <MarketplaceIcon name="arrow" />
      </a>
    </div>
    <template v-else>
      <ol class="activity-timeline">
        <ActivityFeedItem
          v-for="activity in items"
          :key="activity.id"
          :activity="activity"
          @navigate="emit('navigate', $event)"
        />
      </ol>
      <footer v-if="total > pageSize" class="activity-pagination">
        <span>Showing {{ firstItem }}–{{ lastItem }} of {{ total }} activities</span>
        <div class="activity-pagination__controls">
          <button
            class="icon-button activity-pagination__previous"
            type="button"
            aria-label="Previous page"
            :disabled="page === 0"
            @click="emit('update:page', page - 1)"
          >
            <MarketplaceIcon name="arrow" />
          </button>
          <span>Page {{ page + 1 }} of {{ totalPages }}</span>
          <button
            class="icon-button"
            type="button"
            aria-label="Next page"
            :disabled="page + 1 >= totalPages"
            @click="emit('update:page', page + 1)"
          >
            <MarketplaceIcon name="arrow" />
          </button>
        </div>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.activity-feed-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.activity-feed-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}

.activity-feed-header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 650;
}

.activity-feed-header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

.activity-feed-controls {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.activity-search {
  display: flex;
  min-width: 220px;
  min-height: 40px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-muted);
}

.activity-search:focus-within {
  border-color: var(--focus-ring);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.activity-search .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: 0 0 auto;
}

.activity-search input {
  width: 100%;
  min-width: 0;
  padding: var(--space-2) 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
}

.activity-search input::placeholder {
  color: var(--fg-muted);
  opacity: 1;
}

.activity-type-select {
  flex: 0 0 190px;
}

.activity-timeline {
  padding: 0;
  margin: 0;
  list-style: none;
}

.activity-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

.activity-pagination__controls {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.activity-pagination__controls .icon-button {
  width: 36px;
  height: 36px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
}

.activity-pagination__controls .icon-button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}

.activity-pagination__controls .icon-button .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.activity-pagination__previous .icon {
  transform: rotate(180deg);
}

.activity-empty-state {
  display: flex;
  min-height: 300px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-6);
  text-align: center;
}

.activity-empty-state__icon {
  display: grid;
  width: 48px;
  height: 48px;
  place-items: center;
  margin-bottom: var(--space-3);
  border-radius: 50%;
  background: var(--bg-subtle);
  color: var(--link-color);
}

.activity-empty-state h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}

.activity-empty-state p {
  max-width: 44ch;
  margin: var(--space-2) 0 var(--space-4);
  color: var(--fg-secondary);
}

.activity-empty-state .button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  text-decoration: none;
}

.activity-empty-state .button .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.activity-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-danger-bg);
  color: var(--fg-primary);
}

.activity-error p {
  margin: 0;
}

.activity-skeleton-list {
  display: grid;
}

.activity-skeleton-row {
  display: grid;
  min-height: 80px;
  grid-template-columns: minmax(100px, 132px) 18px 44px minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}

.activity-skeleton {
  display: block;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  animation: activity-pulse 1.4s ease-in-out infinite;
}

.activity-skeleton--time {
  width: 100px;
  height: 16px;
  justify-self: end;
}

.activity-skeleton--icon {
  width: 40px;
  height: 40px;
  grid-column: 3;
  border-radius: 50%;
}

.activity-skeleton--body {
  width: min(100%, 280px);
  height: 18px;
  grid-column: 4;
}

@keyframes activity-pulse {
  50% {
    opacity: 0.55;
  }
}

@media (max-width: 900px) {
  .activity-skeleton-row {
    grid-template-columns: 18px 42px minmax(0, 1fr);
  }

  .activity-skeleton--time {
    grid-column: 3;
    justify-self: start;
  }

  .activity-skeleton--icon {
    grid-column: 2;
    grid-row: 1;
  }

  .activity-skeleton--body {
    grid-column: 3;
  }
}

@media (max-width: 640px) {
  .activity-feed-card {
    padding: var(--space-4);
  }

  .activity-feed-header {
    align-items: stretch;
    flex-direction: column;
  }

  .activity-feed-controls {
    align-items: stretch;
    flex-direction: column;
  }

  .activity-search,
  .activity-type-select {
    width: 100%;
    min-width: 0;
    flex-basis: auto;
  }

  .activity-skeleton-row {
    grid-template-columns: 40px minmax(0, 1fr);
  }

  .activity-skeleton--time,
  .activity-skeleton--body {
    grid-column: 2;
    justify-self: start;
  }

  .activity-skeleton--icon {
    grid-column: 1;
    grid-row: 1 / span 2;
  }

  .activity-pagination {
    align-items: flex-start;
    flex-direction: column;
  }

  .activity-error {
    align-items: flex-start;
    flex-direction: column;
  }
}

@media (prefers-reduced-motion: reduce) {
  .activity-skeleton {
    animation: none;
  }
}
</style>
