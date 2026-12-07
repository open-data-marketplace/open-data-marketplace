<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import { computed } from 'vue';
import type { MarketplaceActivityFeedItem } from '../../services/marketplaceActivities';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

type ActivityEventType = MarketplaceActivityFeedItem['event_type'];
type ActivityEntityType = MarketplaceActivityFeedItem['entity_type'];
type ActivityTone = 'viewed' | 'opened' | 'favorites' | 'searches';

const props = defineProps<{ activity: MarketplaceActivityFeedItem }>();
const emit = defineEmits<{ navigate: [route: string] }>();

const entityLabels: Record<ActivityEntityType, string> = {
  data_product: 'data product',
  business_term: 'business term',
  domain: 'domain',
  glossary: 'glossary',
  use_case: 'use case',
};
const eventPresentation: Record<
  ActivityEventType,
  { label: string; icon: string; tone: ActivityTone }
> = {
  view: { label: 'Viewed', icon: 'eye', tone: 'viewed' },
  open: { label: 'Opened', icon: 'document', tone: 'opened' },
  favorite: { label: 'Added to favorites', icon: 'bookmark', tone: 'favorites' },
  search_click: { label: 'Selected from search', icon: 'search', tone: 'searches' },
  update: { label: 'Edited', icon: 'pencil', tone: 'opened' },
  delete: { label: 'Deleted', icon: 'trash', tone: 'searches' },
};
const targetRoutes: Record<ActivityEntityType, (id: number) => string> = {
  data_product: (id) => `products/${id}`,
  business_term: (id) => `business-terms/${id}`,
  domain: (id) => `domains/${id}`,
  glossary: (id) => `glossary/${id}`,
  use_case: (id) => `use-cases/${id}`,
};
const targetActionLabels: Record<ActivityEntityType, string> = {
  data_product: 'View product',
  business_term: 'View term',
  domain: 'View domain',
  glossary: 'View glossary',
  use_case: 'View use case',
};
const presentation = computed(() => eventPresentation[props.activity.event_type]);
// Deletion receipts display only the stable reference and never navigate.
const targetName = computed(
  () =>
    (props.activity.event_type === 'delete' ? null : props.activity.entity_name) ??
    `${entityLabels[props.activity.entity_type]} #${props.activity.entity_id}`,
);
const actionLabel = computed(() => {
  if (props.activity.event_type === 'favorite' || props.activity.event_type === 'search_click') {
    return presentation.value.label;
  }
  return `${presentation.value.label} a ${entityLabels[props.activity.entity_type]}`;
});
const route = computed(() =>
  props.activity.event_type !== 'delete' && props.activity.entity_name
    ? targetRoutes[props.activity.entity_type](props.activity.entity_id)
    : null,
);

function relativeTime(timestamp: string): string {
  const elapsedSeconds = Math.max(0, Math.floor((Date.now() - Date.parse(timestamp)) / 1000));
  if (elapsedSeconds < 60) return 'Just now';
  const formatter = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
  if (elapsedSeconds < 3600) return formatter.format(-Math.floor(elapsedSeconds / 60), 'minute');
  if (elapsedSeconds < 86400) return formatter.format(-Math.floor(elapsedSeconds / 3600), 'hour');
  return formatter.format(-Math.floor(elapsedSeconds / 86400), 'day');
}

function absoluteDate(timestamp: string): string {
  return new Date(timestamp).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function openTarget() {
  if (route.value) emit('navigate', route.value);
}
</script>

<template>
  <li class="activity-row" :class="`activity-row--${presentation.tone}`">
    <div class="activity-row__time">
      <strong>{{ relativeTime(activity.timestamp) }}</strong>
      <span>{{ absoluteDate(activity.timestamp) }}</span>
    </div>
    <span class="activity-row__timeline" aria-hidden="true"><span /></span>
    <span
      class="activity-row__icon"
      :class="`activity-row__icon--${presentation.tone}`"
      aria-hidden="true"
    >
      <MarketplaceIcon :name="presentation.icon" />
    </span>
    <div class="activity-row__body">
      <strong class="activity-row__action">{{ actionLabel }}</strong>
      <button v-if="route" class="activity-row__entity" type="button" @click="openTarget">
        <EntityIcon :entity-type="activity.entity_type" size="sm" /><span
          class="activity-row__entity-name"
          >{{ targetName }}</span
        >
      </button>
      <span v-else class="activity-row__entity"
        ><EntityIcon :entity-type="activity.entity_type" size="sm" /><span
          class="activity-row__entity-name"
          >{{ targetName }}</span
        ></span
      >
    </div>
    <div v-if="route" class="activity-row__actions">
      <button class="button button-secondary activity-row__cta" type="button" @click="openTarget">
        {{ targetActionLabels[activity.entity_type] }}
      </button>
    </div>
  </li>
</template>

<style scoped>
.activity-row {
  position: relative;
  display: grid;
  grid-template-columns: minmax(100px, 132px) 18px 44px minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--space-3);
  padding: var(--space-4) 0;
}

.activity-row + .activity-row {
  border-top: 1px solid var(--border-subtle);
}

.activity-row__time {
  padding-top: var(--space-1);
  text-align: right;
}

.activity-row__time strong,
.activity-row__time span {
  display: block;
}

.activity-row__time strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 650;
}

.activity-row__time span {
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.activity-row__timeline {
  position: relative;
  display: flex;
  min-height: 48px;
  justify-content: center;
}

.activity-row__timeline::before {
  position: absolute;
  top: 0;
  bottom: calc(-1 * var(--space-4));
  width: 1px;
  background: var(--border-default);
  content: '';
}

.activity-row:last-child .activity-row__timeline::before {
  bottom: 50%;
}

.activity-row__timeline span {
  position: relative;
  z-index: 1;
  width: 9px;
  height: 9px;
  margin-top: 16px;
  border: 2px solid var(--bg-surface);
  border-radius: 50%;
  background: var(--link-color);
  box-shadow: 0 0 0 1px var(--border-default);
}

.activity-row__icon {
  display: grid;
  width: 42px;
  height: 42px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
}

.activity-row__icon .icon {
  width: 19px;
  height: 19px;
}

.activity-row__icon--viewed {
  background: var(--status-info-bg);
  color: var(--status-info);
}

.activity-row__icon--opened {
  background: var(--green-050);
  color: var(--green-800);
}

.activity-row__icon--favorites {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}

.activity-row__icon--searches {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}

.activity-row__body {
  min-width: 0;
  padding-top: var(--space-1);
}

.activity-row__action {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}

/* Keep each activity target icon centered beside its name, including wrapped names. */
.activity-row__entity {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 100%;
  padding: 0;
  margin-top: 2px;
  background: none;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
  font-weight: 650;
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
  text-align: left;
}

.activity-row__entity-name {
  min-width: 0;
}

button.activity-row__entity {
  min-height: auto;
  border-radius: 0;
  cursor: pointer;
}

button.activity-row__entity:hover {
  color: var(--link-color);
  text-decoration: underline;
}

.activity-row__actions {
  display: flex;
  align-items: center;
  padding-top: var(--space-1);
}

.activity-row__cta {
  min-height: 36px;
  padding: var(--space-2) var(--space-3);
  font-size: var(--font-size-caption);
}

@media (max-width: 900px) {
  .activity-row {
    grid-template-columns: 18px 42px minmax(0, 1fr);
  }

  .activity-row__timeline {
    grid-column: 1;
    grid-row: 1 / span 3;
  }

  .activity-row__icon {
    grid-column: 2;
  }

  .activity-row__time,
  .activity-row__body,
  .activity-row__actions {
    grid-column: 3;
  }

  .activity-row__time {
    order: 2;
    padding-top: 0;
    text-align: left;
  }

  .activity-row__actions {
    justify-content: flex-start;
  }
}

@media (max-width: 640px) {
  .activity-row {
    grid-template-columns: 40px minmax(0, 1fr);
    gap: var(--space-3);
  }

  .activity-row__timeline {
    display: none;
  }

  .activity-row__icon {
    width: 40px;
    height: 40px;
    grid-column: 1;
    grid-row: 1 / span 2;
  }

  .activity-row__time,
  .activity-row__body,
  .activity-row__actions {
    grid-column: 2;
  }

  .activity-row__time {
    order: initial;
  }

  .activity-row__actions {
    padding-top: 0;
  }
}

:global(:root[data-theme='dark']) .activity-row__icon--favorites {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}
</style>
