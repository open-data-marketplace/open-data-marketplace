<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ArrowDownWideNarrow, Bot, Funnel, Plug, RefreshCw, UserRound } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { getMcpLog } from '../../services/mcpLog';
import type { McpLogOptions } from '../../services/mcpLog';
import type { McpLogEntry } from '../../services/generated/mcp_log_entry';
import type { McpLogPage } from '../../services/generated/mcp_log_page';

// Draft filters apply together; pagination always uses the last submitted filter combination.
const outcome = ref<McpLogEntry['outcome'] | ''>('');
const callerKind = ref<McpLogEntry['caller_kind'] | ''>('');
const search = ref('');
const page = ref<McpLogPage | null>(null);
const loading = ref(false);
const error = ref('');
const showFilters = ref(false);
const pageSize = 100;
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const outcomeLabels = { succeeded: 'Succeeded', denied: 'Denied', failed: 'Failed' };
const outcomeOptions: AppSelectOption<McpLogEntry['outcome'] | ''>[] = [
  { value: '', label: 'All outcomes' },
  { value: 'succeeded', label: 'Succeeded' },
  { value: 'denied', label: 'Denied' },
  { value: 'failed', label: 'Failed' },
];
const toolSearch = ref('');
const actorOptions: AppSelectOption<McpLogEntry['caller_kind'] | ''>[] = [
  { value: '', label: 'All actors' },
  { value: 'user', label: 'Users' },
  { value: 'agent', label: 'External agents' },
];
const filters = ref<Omit<McpLogOptions, 'offset' | 'limit'>>({});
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
    let result = await getMcpLog({ ...filters.value, offset, limit: pageSize }, controller.signal);
    if (!active) return;
    if (offset > 0 && offset >= result.total) {
      // History retention may reduce filtered matches; return to the first valid page.
      requestedOffset = 0;
      result = await getMcpLog({ ...filters.value, offset: 0, limit: pageSize }, controller.signal);
    }
    if (active) page.value = result;
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'MCP history could not be loaded.';
  } finally {
    if (active) loading.value = false;
  }
}
function applyFilters() {
  // Submitting or pressing Enter starts at the newest matching entry.
  if (loading.value) return;
  filters.value = {
    outcome: outcome.value || undefined,
    caller_kind: callerKind.value || undefined,
    actor_search: search.value.trim(),
    tool_search: toolSearch.value.trim(),
  };
  void load(0);
}
function resetFilters() {
  // One action restores the complete invocation history and first page.
  outcome.value = '';
  callerKind.value = '';
  search.value = '';
  toolSearch.value = '';
  applyFilters();
}
function changePage(number: number) {
  // Reuse the shared pager while keeping the API's bounded offset contract.
  void load((number - 1) * pageSize);
}
function actorName(entry: McpLogEntry) {
  // Invocation snapshots keep the original caller label even after a profile is renamed or deleted.
  return entry.caller_kind === 'agent'
    ? (entry.agent_name ?? `Agent #${entry.agent_id}`)
    : (entry.username ?? 'Unknown user');
}
</script>

<template>
  <section class="log-panel" aria-labelledby="mcp-log-title" :aria-busy="loading">
    <header class="log-heading">
      <span class="log-icon"><Plug aria-hidden="true" /></span>
      <div>
        <h3 id="mcp-log-title">MCP log</h3>
        <p>Review tool calls by people and external agents.</p>
      </div>
      <div class="log-heading-actions">
        <button
          class="button button-secondary log-refresh"
          type="button"
          :aria-expanded="showFilters"
          aria-controls="mcp-log-filters"
          @click="showFilters = !showFilters"
        >
          <Funnel aria-hidden="true" /> Filters
        </button>
        <button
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
      id="mcp-log-filters"
      v-show="showFilters"
      class="card card--compact log-filters mcp-filters"
      role="group"
      aria-label="MCP log filters"
    >
      <AppSelect
        id="mcp-outcome"
        v-model="outcome"
        label="Outcome"
        :options="outcomeOptions"
        :disabled="loading"
      />
      <AppSelect
        id="mcp-caller-kind"
        v-model="callerKind"
        label="Caller type"
        :options="actorOptions"
        :disabled="loading"
      />
      <div class="log-search">
        <span class="log-filter-label">User or agent</span>
        <MarketplaceSearchField
          id="mcp-search"
          v-model="search"
          label="User or agent"
          placeholder="Username, email, agent name or ID"
          :max-length="255"
          :disabled="loading"
          compact
          @submit.prevent="applyFilters"
        />
      </div>
      <div class="log-search">
        <span class="log-filter-label">Tool name</span>
        <MarketplaceSearchField
          id="mcp-tool-search"
          v-model="toolSearch"
          label="Tool name"
          placeholder="Search tool names"
          :max-length="100"
          :disabled="loading"
          compact
          @submit.prevent="applyFilters"
        />
      </div>
      <div class="log-filter-actions">
        <button class="button" type="button" :disabled="loading" @click="applyFilters">
          Apply filters
        </button>
        <button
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
        v-if="filters.outcome || filters.caller_kind || filters.actor_search || filters.tool_search"
      >
        Filters applied.</span
      >
    </p>
    <p v-if="loading" role="status">Loading MCP history…</p>
    <div v-if="error" class="log-error" role="alert">
      <p>{{ error }}</p>
      <button class="button button-secondary" type="button" @click="load(requestedOffset)">
        Retry MCP log
      </button>
    </div>
    <template v-if="page">
      <TechnicalMetadataPagination
        :offset="page.offset"
        :count="page.items.length"
        :total="page.total"
        :page-size="pageSize"
        singular="MCP entry"
        plural="MCP entries"
        :loading="loading"
        @page="changePage"
      />
      <p v-if="!page.items.length" class="log-empty" role="status">
        No MCP entries found. Try changing or resetting the filters.
      </p>
      <table v-else class="log-table mcp-table">
        <caption class="sr-only">
          Recorded MCP tool calls, newest first
        </caption>
        <thead>
          <tr>
            <th scope="col" aria-sort="descending">
              <span class="log-sort">Timestamp <ArrowDownWideNarrow aria-hidden="true" /></span>
            </th>
            <th scope="col">Tool</th>
            <th scope="col">User or agent</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in page.items" :key="entry.id">
            <td>
              <span class="log-mobile-label" aria-hidden="true">Timestamp</span>
              <time :datetime="entry.timestamp"
                >{{ new Date(entry.timestamp).toLocaleDateString()
                }}<span class="log-muted">{{
                  new Date(entry.timestamp).toLocaleTimeString()
                }}</span></time
              >
            </td>
            <th scope="row" class="log-record">
              <span class="log-mobile-label" aria-hidden="true">Tool</span>
              <span>{{ entry.tool_name }}</span>
              <span v-if="entry.action" class="log-muted">Action: {{ entry.action }}</span>
              <details>
                <summary>View call details</summary>
                <p>Correlation ID: {{ entry.correlation_id }}</p>
                <p>
                  Receipt ID: {{ entry.id
                  }}<span v-if="entry.domain_id !== null"> · Domain ID: {{ entry.domain_id }}</span>
                </p>
              </details>
            </th>
            <td class="log-actor">
              <span class="log-mobile-label" aria-hidden="true">User or agent</span>
              <span class="log-actor-kind"
                ><Bot v-if="entry.caller_kind === 'agent'" aria-hidden="true" /><UserRound
                  v-else
                  aria-hidden="true"
                />{{ entry.caller_kind === 'agent' ? 'External agent' : 'User' }}</span
              >
              <strong>{{ actorName(entry) }}</strong>
              <span v-if="entry.email" class="log-muted">{{ entry.email }}</span>
              <span
                v-if="entry.caller_kind === 'agent' && entry.agent_id !== null"
                class="log-muted"
                >Agent ID: {{ entry.agent_id }}</span
              >
            </td>
            <td class="mcp-result">
              <span class="log-mobile-label" aria-hidden="true">Result</span>
              <MarketplaceStatusBadge
                :label="outcomeLabels[entry.outcome]"
                :tone="
                  entry.outcome === 'succeeded'
                    ? 'success'
                    : entry.outcome === 'denied'
                      ? 'warning'
                      : 'danger'
                "
              />
              <span class="log-muted"
                >HTTP {{ entry.status_code }} · {{ entry.duration_ms }} ms</span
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
        singular="MCP entry"
        plural="MCP entries"
        :loading="loading"
        @page="changePage"
      />
    </template>
    <p class="log-muted">
      Caller names and emails reflect the recorded invocation. Prompts, arguments, credentials and
      results are excluded. Viewing this history does not change it.
    </p>
  </section>
</template>

<style scoped src="./SettingsLogPanel.css"></style>
<style scoped>
/* MCP history shares the audit layout while reserving room for tools and execution outcomes. */
.mcp-filters {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.5fr) minmax(0, 1.5fr);
}
.mcp-filters .log-filter-actions {
  grid-column: 1 / -1;
}
.mcp-table thead th:nth-child(2),
.mcp-table thead th:nth-child(3) {
  width: 30%;
}
.mcp-result > .log-muted {
  display: block;
  margin-top: var(--space-1);
}
@media (width <= 1000px) {
  .mcp-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .mcp-table th {
    grid-column: 1 / -1;
  }
  .mcp-result {
    grid-column: 2;
    grid-row: 1;
  }
}
@media (width <= 450px) {
  .mcp-filters {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
