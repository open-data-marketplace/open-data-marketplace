<script setup lang="ts">
import { ref, watch } from 'vue';
import { listDomainActivity } from '../../services/domains';
import type { DomainActivityItem } from '../../services/generated/domain_activity_item';
import type { DomainActivityPage } from '../../services/generated/domain_activity_page';
import AppSelect from '../shared/AppSelect.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import UserLink from '../shared/UserLink.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

const props = defineProps<{ domainId: number; domainName: string }>();
const emit = defineEmits<{ viewDomain: [] }>();
const pageSize = 20;
const page = ref<DomainActivityPage>({ items: [], total: 0 });
const search = ref('');
const operation = ref('all');
const offset = ref(0);
const reload = ref(0);
const loading = ref(true);
const error = ref(false);
const receipt = ref<DomainActivityItem | null>(null);
const dialog = ref<HTMLDialogElement | null>(null);
const operations = {
  create: { label: 'Created', icon: 'plus' },
  update: { label: 'Edited', icon: 'pencil' },
  delete: { label: 'Deleted', icon: 'trash' },
};
const options = [
  { value: 'all', label: 'All activity types' },
  ...Object.entries(operations).map(([value, { label }]) => ({ value, label })),
];
const entities = {
  domain: { label: 'Data domain', route: 'domains' },
  data_product: { label: 'Data product', route: 'products' },
  business_term: { label: 'Business term', route: 'business-terms' },
  glossary: { label: 'Glossary', route: 'glossary' },
  use_case: { label: 'Use case', route: 'use-cases' },
};
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

watch(
  [search, operation],
  () => {
    offset.value = 0;
  },
  { flush: 'sync' },
);
watch(
  [search, operation, offset, reload],
  async (_, previous, onCleanup) => {
    // Cancel stale requests when the user searches, changes filters or leaves the tab.
    const controller = new AbortController();
    const query = new URLSearchParams({ offset: String(offset.value), limit: String(pageSize) });
    if (search.value.trim()) query.set('search', search.value.trim());
    if (operation.value !== 'all') query.set('operation', operation.value);
    loading.value = true;
    error.value = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    onCleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
    if (previous?.[0] !== undefined && previous[0] !== search.value)
      await new Promise<void>((resolve) => {
        timer = setTimeout(resolve, 250);
        controller.signal.addEventListener('abort', () => resolve(), { once: true });
      });
    if (controller.signal.aborted) return;
    try {
      const result = await listDomainActivity(props.domainId, query, controller.signal);
      if (!controller.signal.aborted) page.value = result;
    } catch {
      if (!controller.signal.aborted) error.value = true;
    } finally {
      if (!controller.signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);

// A same-domain link selects Overview even when the URL is already open.
function openDomainOverview(event: MouseEvent, item: DomainActivityItem) {
  if (
    item.entity_type === 'domain' &&
    item.entity_id === props.domainId &&
    !event.altKey &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.shiftKey
  ) {
    event.preventDefault();
    emit('viewDomain');
  }
}

// A retained receipt opens in place because the removed item's detail route is gone.
function openReceipt(item: DomainActivityItem) {
  receipt.value = item;
  dialog.value?.showModal();
}
</script>

<template>
  <div class="domain-activity" :aria-busy="loading">
    <header class="domain-activity__header">
      <div>
        <h2>Activity</h2>
        <p>Catalogue changes in {{ domainName }}</p>
      </div>
      <div class="domain-activity__filters">
        <label class="domain-activity__search">
          <MarketplaceIcon name="search" />
          <span class="sr-only">Search activity</span>
          <input v-model="search" type="search" placeholder="Search activity…" />
        </label>
        <AppSelect
          id="domain-activity-type"
          v-model="operation"
          label="Activity type"
          :options="options"
          label-hidden
          size="compact"
        />
      </div>
    </header>
    <p v-if="loading" role="status">Loading activity…</p>
    <div v-else-if="error" role="alert">
      <p>Activity is unavailable right now.</p>
      <button class="button button-secondary" type="button" @click="reload++">Retry</button>
    </div>
    <p v-else-if="!page.items.length">
      {{
        search.trim() || operation !== 'all'
          ? 'No matching activity.'
          : 'No catalogue changes are available for this domain.'
      }}
    </p>
    <template v-else>
      <table class="domain-activity__table" aria-label="Data Domain activity">
        <thead>
          <tr>
            <th scope="col">Person</th>
            <th scope="col">Activity</th>
            <th scope="col">Item</th>
            <th scope="col">When</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in page.items" :key="item.id">
            <td>
              <div class="domain-activity__identity">
                <InitialsAvatar size="small" :name="item.actor_name" />
                <div>
                  <UserLink :user-id="item.actor_user_id" :display-name="item.actor_name" />
                  <small v-if="item.actor_username">@{{ item.actor_username }}</small>
                </div>
              </div>
            </td>
            <td>
              <span
                class="domain-activity__operation"
                :class="`domain-activity__operation--${item.operation}`"
              >
                <MarketplaceIcon :name="operations[item.operation].icon" />
                {{ operations[item.operation].label }}
              </span>
            </td>
            <td>
              <div class="domain-activity__identity">
                <EntityIcon :entity-type="item.entity_type" size="sm" />
                <div>
                  <template v-if="item.operation === 'delete'">
                    <span>{{ entities[item.entity_type].label }} #{{ item.entity_id }}</span>
                    <button
                      type="button"
                      class="domain-activity__receipt"
                      @click="openReceipt(item)"
                    >
                      View deletion details
                    </button>
                  </template>
                  <template v-else>
                    <a
                      :href="`#${entities[item.entity_type].route}/${item.entity_id}`"
                      @click="openDomainOverview($event, item)"
                      >{{ item.entity_name }}</a
                    >
                    <small>{{ entities[item.entity_type].label }} · #{{ item.entity_id }}</small>
                  </template>
                </div>
              </div>
            </td>
            <td>
              <time :datetime="item.timestamp">{{
                dateTime.format(new Date(item.timestamp))
              }}</time>
            </td>
          </tr>
        </tbody>
      </table>
      <TechnicalMetadataPagination
        :offset="offset"
        :count="page.items.length"
        :total="page.total"
        :page-size="pageSize"
        singular="change"
        plural="changes"
        :loading="loading"
        hide-single-page
        @page="offset = ($event - 1) * pageSize"
      />
    </template>
    <dialog ref="dialog" class="domain-activity__dialog" aria-labelledby="domain-deletion-title">
      <template v-if="receipt">
        <h2 id="domain-deletion-title">Deletion details</h2>
        <dl>
          <dt>Item</dt>
          <dd>{{ entities[receipt.entity_type].label }} #{{ receipt.entity_id }}</dd>
          <dt>Deleted by</dt>
          <dd><UserLink :user-id="receipt.actor_user_id" :display-name="receipt.actor_name" /></dd>
          <dt>When</dt>
          <dd>{{ dateTime.format(new Date(receipt.timestamp)) }}</dd>
          <dt>Audit receipt</dt>
          <dd>#{{ receipt.id }}</dd>
        </dl>
      </template>
      <form method="dialog">
        <button type="submit" class="button button-secondary" autofocus>Close</button>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
.domain-activity__header,
.domain-activity__filters,
.domain-activity__identity,
.domain-activity__search {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.domain-activity__header {
  justify-content: space-between;
  flex-wrap: wrap;
  margin-bottom: var(--space-5);
}

.domain-activity h2,
.domain-activity p {
  margin: 0;
}

.domain-activity p,
.domain-activity small {
  color: var(--fg-secondary);
}

.domain-activity small,
.domain-activity__receipt {
  display: block;
}

.domain-activity__search {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.domain-activity__search input {
  min-width: 0;
  color: var(--fg-primary);
  background: transparent;
  border: 0;
}

.domain-activity__search .icon,
.domain-activity__operation .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.domain-activity__table {
  width: 100%;
  border-collapse: collapse;
  text-align: start;
}

.domain-activity__table th,
.domain-activity__table td {
  padding: var(--space-3) var(--space-4);
  text-align: start;
  border-bottom: 1px solid var(--border-default);
}

.domain-activity__table th {
  background: var(--bg-subtle);
}

.domain-activity__table td:last-child {
  white-space: nowrap;
}

.domain-activity__identity {
  overflow-wrap: anywhere;
}

.domain-activity__table a,
.domain-activity__table :deep(a.user-link),
.domain-activity__receipt {
  color: var(--link-color);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 0.15em;
}

.domain-activity__receipt {
  padding: 0;
  background: none;
  border: 0;
  cursor: pointer;
}

.domain-activity__operation {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  color: var(--status-info);
  background: var(--status-info-bg);
}

.domain-activity__operation--create {
  color: var(--status-success);
  background: var(--status-success-bg);
}

.domain-activity__operation--delete {
  color: var(--status-danger);
  background: var(--status-danger-bg);
}

.domain-activity__dialog {
  width: min(calc(100vw - var(--space-8)), var(--tag-dialog-width));
  padding: var(--space-6);
  color: var(--fg-primary);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

.domain-activity__dialog dt {
  font-weight: 600;
}

.domain-activity__dialog dd {
  margin: 0 0 var(--space-3);
}

@media (width <= 720px) {
  .domain-activity__filters {
    flex-wrap: wrap;
  }

  .domain-activity__table thead {
    position: absolute;
    clip-path: inset(50%);
  }

  .domain-activity__table tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    border-bottom: 1px solid var(--border-default);
  }

  .domain-activity__table td {
    padding: var(--space-2);
    border: 0;
  }

  .domain-activity__table td:nth-child(3),
  .domain-activity__table td:last-child {
    grid-column: 1 / -1;
  }
}
</style>
