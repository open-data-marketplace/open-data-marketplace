<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import {
  ArrowDownWideNarrow,
  AppWindow,
  Bot,
  Funnel,
  History,
  RefreshCw,
  UserRound,
} from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { getAuditLog } from '../../services/auditLog';
import type { AuditLogOptions } from '../../services/auditLog';
import type { AuditLogEntry } from '../../services/generated/audit_log_entry';
import type { AuditLogPage } from '../../services/generated/audit_log_page';

// Draft filters apply together; pagination always uses the last submitted filter combination.
const operation = ref<AuditLogEntry['operation'] | ''>('');
const actorKind = ref<AuditLogEntry['actor_kind'] | ''>('');
const search = ref('');
const page = ref<AuditLogPage | null>(null);
const loading = ref(false);
const error = ref('');
const showFilters = ref(false);
const pageSize = 100;
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const actionLabels = { create: 'Create', update: 'Update', delete: 'Delete' };
const actionOptions: AppSelectOption<AuditLogEntry['operation'] | ''>[] = [
  { value: '', label: 'All actions' },
  { value: 'create', label: 'Create' },
  { value: 'update', label: 'Update' },
  { value: 'delete', label: 'Delete' },
];
const actorOptions: AppSelectOption<AuditLogEntry['actor_kind'] | ''>[] = [
  { value: '', label: 'All actors' },
  { value: 'user', label: 'Users' },
  { value: 'agent', label: 'External agents' },
  { value: 'application', label: 'External applications' },
];
const filters = ref<Omit<AuditLogOptions, 'offset' | 'limit'>>({});
let requestedOffset = 0;
let active = true;
let controller: AbortController | undefined;

onMounted(() => void load(0));
onBeforeUnmount(() => {
  // Leaving settings cancels the request and prevents a late response reviving this view.
  active = false;
  controller?.abort();
});
async function load(offset: number) {
  // Clear old rows while criteria change so another actor's results never appear under new filters.
  if (loading.value) return;
  loading.value = true;
  requestedOffset = offset;
  page.value = null;
  error.value = '';
  controller = new AbortController();
  try {
    let result = await getAuditLog(
      { ...filters.value, offset, limit: pageSize },
      controller.signal,
    );
    if (!active) return;
    if (offset > 0 && offset >= result.total) {
      // A renamed or deleted profile may reduce filtered matches; return to the first valid page.
      requestedOffset = 0;
      result = await getAuditLog(
        { ...filters.value, offset: 0, limit: pageSize },
        controller.signal,
      );
    }
    if (active) page.value = result;
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Audit history could not be loaded.';
  } finally {
    if (active) loading.value = false;
  }
}
function applyFilters() {
  // Submitting or pressing Enter starts at the newest matching entry.
  if (loading.value) return;
  filters.value = {
    operation: operation.value || undefined,
    actor_kind: actorKind.value || undefined,
    actor_search: search.value.trim(),
  };
  void load(0);
}
function resetFilters() {
  // One action restores the complete change history and first page.
  operation.value = '';
  actorKind.value = '';
  search.value = '';
  applyFilters();
}
function changePage(number: number) {
  // Reuse the shared pager while keeping the API's bounded offset contract.
  void load((number - 1) * pageSize);
}
function actorName(entry: AuditLogEntry) {
  // Deleted profiles retain their stable identity rather than acquiring an invented historical name.
  if (entry.actor_kind === 'application')
    return entry.application_name ?? `Application #${entry.application_id}`;
  return entry.actor_kind === 'agent'
    ? (entry.agent_name ?? `Agent #${entry.agent_id}`)
    : (entry.username ?? `User #${entry.user_id}`);
}
</script>

<template>
  <section class="log-panel" aria-labelledby="audit-log-title" :aria-busy="loading">
    <header class="log-heading">
      <span class="log-icon"><History aria-hidden="true" /></span>
      <div>
        <h3 id="audit-log-title">Audit log</h3>
        <p>Review successful changes by people, external agents and external applications.</p>
      </div>
      <div class="log-heading-actions">
        <button
          class="button button-secondary log-refresh"
          type="button"
          :aria-expanded="showFilters"
          aria-controls="audit-log-filters"
          @click="showFilters = !showFilters"
        >
          <Funnel aria-hidden="true" /> Filters</button
        ><button
          class="button button-secondary log-refresh"
          type="button"
          :disabled="loading"
          @click="load(page?.offset ?? requestedOffset)"
        >
          <RefreshCw aria-hidden="true" /> Refresh log
        </button>
      </div>
    </header>
    <div
      id="audit-log-filters"
      v-show="showFilters"
      class="card card--compact log-filters"
      role="group"
      aria-label="Audit log filters"
    >
      <AppSelect
        id="audit-action"
        v-model="operation"
        label="Action type"
        :options="actionOptions"
        :disabled="loading"
      />
      <AppSelect
        id="audit-actor-kind"
        v-model="actorKind"
        label="Actor type"
        :options="actorOptions"
        :disabled="loading"
      />
      <div class="log-search">
        <span class="log-filter-label">Actor</span>
        <MarketplaceSearchField
          id="audit-search"
          v-model="search"
          label="Actor"
          placeholder="Username, email, agent/application name or ID"
          :max-length="255"
          :disabled="loading"
          compact
          @submit.prevent="applyFilters"
        />
      </div>
      <div class="log-filter-actions">
        <button class="button" type="button" :disabled="loading" @click="applyFilters">
          Apply filters</button
        ><button
          class="button button-secondary"
          type="button"
          :disabled="loading"
          @click="resetFilters"
        >
          Reset
        </button>
      </div>
    </div>
    <p class="log-muted">
      Newest first · 100 entries per page · Times shown in {{ timezone }}.<span
        v-if="filters.operation || filters.actor_kind || filters.actor_search"
      >
        Filters applied.</span
      >
    </p>
    <p v-if="loading" role="status">Loading audit history…</p>
    <div v-if="error" class="log-error" role="alert">
      <p>{{ error }}</p>
      <button class="button button-secondary" type="button" @click="load(requestedOffset)">
        Retry audit log
      </button>
    </div>
    <template v-if="page">
      <TechnicalMetadataPagination
        :offset="page.offset"
        :count="page.items.length"
        :total="page.total"
        :page-size="pageSize"
        singular="audit entry"
        plural="audit entries"
        :loading="loading"
        @page="changePage"
      />
      <p v-if="!page.items.length" class="log-empty" role="status">
        No audit entries found. Try changing or resetting the filters.
      </p>
      <table v-else class="log-table">
        <caption class="sr-only">
          Successful Marketplace changes, newest first
        </caption>
        <thead>
          <tr>
            <th scope="col" aria-sort="descending">
              <span class="log-sort">Timestamp <ArrowDownWideNarrow aria-hidden="true" /></span>
            </th>
            <th scope="col">Action</th>
            <th scope="col">Changed record</th>
            <th scope="col">Actor</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in page.items" :key="entry.id">
            <td class="log-timestamp">
              <span class="log-mobile-label" aria-hidden="true">Timestamp</span
              ><time :datetime="entry.timestamp"
                >{{ new Date(entry.timestamp).toLocaleDateString()
                }}<span class="log-muted">{{
                  new Date(entry.timestamp).toLocaleTimeString()
                }}</span></time
              >
            </td>
            <td>
              <span class="log-mobile-label" aria-hidden="true">Action</span
              ><MarketplaceStatusBadge :label="actionLabels[entry.operation]" />
            </td>
            <th scope="row" class="log-record">
              <span class="log-mobile-label" aria-hidden="true">Changed record</span
              ><span class="log-object-type">{{ entry.object_type.replace(/_/g, ' ') }}</span
              ><span class="log-muted">#{{ entry.object_id }}</span>
              <details>
                <summary>View change details</summary>
                <p>{{ entry.description }}</p>
              </details>
            </th>
            <td class="log-actor">
              <span class="log-mobile-label" aria-hidden="true">Actor</span
              ><span class="log-actor-kind"
                ><Bot v-if="entry.actor_kind === 'agent'" aria-hidden="true" /><AppWindow
                  v-else-if="entry.actor_kind === 'application'"
                  aria-hidden="true"
                /><UserRound v-else aria-hidden="true" />{{
                  entry.actor_kind === 'agent'
                    ? 'External agent'
                    : entry.actor_kind === 'application'
                      ? 'External application'
                      : 'User'
                }}</span
              ><strong>{{ actorName(entry) }}</strong
              ><span v-if="entry.actor_kind === 'user' && entry.email" class="log-muted">{{
                entry.email
              }}</span
              ><span class="log-muted"
                >{{
                  entry.actor_kind === 'agent'
                    ? 'Agent'
                    : entry.actor_kind === 'application'
                      ? 'Application'
                      : 'User'
                }}
                ID:
                {{
                  entry.actor_kind === 'agent'
                    ? entry.agent_id
                    : entry.actor_kind === 'application'
                      ? entry.application_id
                      : entry.user_id
                }}</span
              >
            </td>
          </tr>
        </tbody>
      </table>
      <TechnicalMetadataPagination
        v-if="page.items.length > 10"
        :offset="page.offset"
        :count="page.items.length"
        :total="page.total"
        :page-size="pageSize"
        singular="audit entry"
        plural="audit entries"
        :loading="loading"
        @page="changePage"
      />
    </template>
    <p class="log-muted">
      Names and emails reflect current profiles. Deleted actors remain identifiable by ID. Viewing
      this history does not change it.
    </p>
  </section>
</template>

<style scoped src="./SettingsLogPanel.css"></style>
