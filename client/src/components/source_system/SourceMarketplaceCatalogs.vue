<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import { Database, Shield, RefreshCw, Search } from '@lucide/vue';
import MarketplaceCatalogPicker from './MarketplaceCatalogPicker.vue';
import UnityCatalogFetchDialog from './UnityCatalogFetchDialog.vue';
import type { MarketplaceCatalogRow } from '../../services/generated/marketplace_catalog_row';
import {
  getMarketplaceCatalogOptions,
  getMarketplaceCatalogSettings,
  saveMarketplaceCatalogSettings,
} from '../../services/sourceMarketplaceCatalogs';

const props = defineProps<{ sourceId: number }>();
const rows = ref<MarketplaceCatalogRow[]>([]);
const catalogs = ref<string[]>([]);
const eligibleDomainIds = ref<number[]>([]);
const catalogsByDomain = ref<Record<string, string[]>>({});
const revision = ref('');
const filter = ref('');
const error = ref('');
const catalogError = ref('');
const message = ref('');
const refreshing = ref(false);
const loading = ref(false);
const saving = ref(false);
const original = ref('');
const number = new Intl.NumberFormat();
const fields = [
  {
    key: 'within_domain',
    label: 'Within-domain catalog',
    owner: 'Data Domain team',
  },
  {
    key: 'cross_domain',
    label: 'Cross-domain catalog',
    owner: 'Central Data Management',
  },
] as const;

// Keep hidden saved assignments intact; only domains with matching published catalog mappings are shown.
const eligibleRows = computed(() => {
  const eligible = new Set(eligibleDomainIds.value);
  return rows.value.filter((row) => eligible.has(row.domain_id));
});
const filtered = computed(() =>
  eligibleRows.value.filter((row) =>
    row.domain_name.toLocaleLowerCase().includes(filter.value.trim().toLocaleLowerCase()),
  ),
);
const pending = computed(() =>
  eligibleRows.value.reduce(
    (count, row) => count + fields.filter(({ key }) => !row[key]).length,
    0,
  ),
);
const dirty = computed(() => original.value !== JSON.stringify(rows.value));

async function refresh(sourceId = props.sourceId) {
  // Refresh provider options independently so saved assignments survive a connection failure.
  refreshing.value = true;
  catalogError.value = '';
  try {
    const options = await getMarketplaceCatalogOptions(sourceId);
    if (sourceId === props.sourceId) {
      catalogs.value = options.catalogs;
      eligibleDomainIds.value = options.eligible_domain_ids;
      catalogsByDomain.value = options.catalogs_by_domain;
    }
  } catch (failure) {
    if (sourceId === props.sourceId)
      catalogError.value =
        failure instanceof ApiError && [401, 403].includes(failure.status)
          ? failure.message
          : 'Catalogs could not be fetched from Unity Catalog. Check the source system configuration and try again.';
  } finally {
    if (sourceId === props.sourceId) refreshing.value = false;
  }
}

async function load(sourceId: number) {
  // Every registration starts from its own persisted assignment revision and catalog snapshot.
  loading.value = true;
  error.value = '';
  message.value = '';
  revision.value = '';
  catalogs.value = [];
  eligibleDomainIds.value = [];
  catalogsByDomain.value = {};
  rows.value = [];
  original.value = '';
  saving.value = false;
  void refresh(sourceId);
  try {
    const settings = await getMarketplaceCatalogSettings(sourceId);
    if (sourceId !== props.sourceId) return;
    rows.value = settings.domains;
    revision.value = settings.revision;
    original.value = JSON.stringify(rows.value);
  } catch (failure) {
    if (sourceId === props.sourceId)
      error.value = failure instanceof Error ? failure.message : 'Unable to load assignments';
  } finally {
    if (sourceId === props.sourceId) loading.value = false;
  }
}

async function save() {
  // Use the loaded revision so another administrator's newer changes are preserved.
  const sourceId = props.sourceId;
  saving.value = true;
  error.value = '';
  message.value = '';
  try {
    const settings = await saveMarketplaceCatalogSettings(sourceId, {
      revision: revision.value,
      domains: rows.value,
    });
    if (sourceId !== props.sourceId) return;
    rows.value = settings.domains;
    revision.value = settings.revision;
    original.value = JSON.stringify(rows.value);
    message.value = 'Catalog assignments saved.';
  } catch (failure) {
    if (sourceId === props.sourceId)
      error.value = failure instanceof Error ? failure.message : 'Unable to save assignments';
  } finally {
    if (sourceId === props.sourceId) saving.value = false;
  }
}

watch(
  () => props.sourceId,
  (sourceId) => void load(sourceId),
  { immediate: true },
);
</script>

<template>
  <!-- Both Unity destinations share the same fetching dialog and close it when the request settles. -->
  <UnityCatalogFetchDialog v-if="refreshing" state="loading" />
  <section class="marketplace-catalogs" aria-labelledby="marketplace-catalogs-heading">
    <h2 id="marketplace-catalogs-heading">Marketplace catalogs</h2>
    <!-- Explain how these destinations deliver approved data access before administrators assign them. -->
    <aside class="marketplace-catalogs__intro" aria-labelledby="marketplace-catalogs-purpose">
      <div class="marketplace-catalogs__intro-layout">
        <span class="marketplace-catalogs__icon" aria-hidden="true">
          <Database :size="40" /><Shield :size="28" />
        </span>
        <div>
          <h3 id="marketplace-catalogs-purpose">Secure access for approved Use Case Activities</h3>
          <p>
            Choose where Marketplace deploys secure views of the data requested by teams. After a
            Data Use Contract is approved, its requested tables are exposed as views in a dedicated
            schema for the Use Case Activity.
          </p>
          <ol class="marketplace-catalogs__steps" aria-label="Secure view deployment">
            <li>
              <strong>Request &amp; approve</strong>
              <p>Agree which tables and data access the activity needs.</p>
            </li>
            <li>
              <strong>Deploy a dedicated schema</strong>
              <p>Create a contract schema in the assigned Marketplace catalog.</p>
            </li>
            <li>
              <strong>Access secure views</strong>
              <p>Teams use views of the approved tables for their activity.</p>
            </li>
          </ol>
        </div>
      </div>
      <p>Deployment applies the contract’s approved column access, masking and row filters.</p>
    </aside>
    <p v-if="catalogError" class="marketplace-catalogs__notice source-error" role="alert">
      {{ catalogError }}
      <button
        type="button"
        class="source-text-button"
        @click="revision ? refresh() : load(sourceId)"
      >
        Retry
      </button>
    </p>
    <div v-else class="source-card marketplace-catalogs__destinations">
      <div class="marketplace-catalogs__toolbar">
        <h3>Catalog destinations</h3>
        <label class="marketplace-catalogs__filter">
          <Search :size="16" aria-hidden="true" />
          <input
            v-model="filter"
            type="search"
            aria-label="Filter Data Domains"
            placeholder="Filter Data Domains"
          />
        </label>
        <small v-if="refreshing" class="marketplace-catalogs__availability" role="status"
          >Fetching catalogs…</small
        >
        <small v-else-if="!catalogError" class="marketplace-catalogs__availability" role="status"
          ><span class="marketplace-catalogs__dot"></span
          >{{ number.format(catalogs.length) }} catalogs available</small
        >
        <button
          type="button"
          class="button button-secondary secondary-button"
          :disabled="refreshing || saving"
          @click="refresh()"
        >
          <RefreshCw :size="15" aria-hidden="true" /> Refresh catalogs
        </button>
      </div>
      <p v-if="error" class="marketplace-catalogs__notice source-error" role="alert">{{ error }}</p>
      <button
        v-if="error && !revision && !loading"
        class="button button-secondary marketplace-catalogs__notice"
        type="button"
        @click="load(sourceId)"
      >
        Retry loading assignments
      </button>
      <p v-if="loading" class="marketplace-catalogs__notice" role="status">
        Loading catalog assignments…
      </p>
      <template v-else-if="revision">
        <table class="marketplace-catalogs__table">
          <thead>
            <tr>
              <th scope="col">Data Domain</th>
              <th v-for="field in fields" :key="field.key" scope="col">
                {{ field.label }}<small>{{ field.owner }}</small>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in filtered" :key="row.domain_id">
              <th scope="row">{{ row.domain_name }}</th>
              <td v-for="field in fields" :key="field.key">
                <span class="marketplace-catalogs__mobile-label">{{ field.label }}</span>
                <MarketplaceCatalogPicker
                  v-model="row[field.key]"
                  :label="`${row.domain_name} ${field.label.toLowerCase()}`"
                  :catalogs="catalogsByDomain[row.domain_id] ?? []"
                  :disabled="refreshing || saving || !!catalogError"
                />
              </td>
            </tr>
          </tbody>
        </table>
        <p
          v-if="!filtered.length && !refreshing && !catalogError"
          class="marketplace-catalogs__notice"
        >
          {{
            eligibleRows.length
              ? 'No matching Data Domains'
              : 'No Data Domains have catalogs assigned by the published mappings.'
          }}
        </p>
        <div class="marketplace-catalogs__footer">
          <small
            >{{ number.format(eligibleRows.length) }}
            {{ eligibleRows.length === 1 ? 'Data Domain' : 'Data Domains' }} ·
            {{ number.format(pending) }}
            {{ pending === 1 ? 'catalog assignment' : 'catalog assignments' }} pending</small
          >
          <span v-if="message" role="status">{{ message }}</span>
          <button
            type="button"
            class="button button-primary"
            :disabled="!dirty || saving || refreshing || !!catalogError"
            @click="save"
          >
            {{ saving ? 'Saving…' : 'Save assignments' }}
          </button>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.marketplace-catalogs {
  display: grid;
  gap: var(--space-5);
}
.marketplace-catalogs h2,
.marketplace-catalogs h3 {
  margin: 0;
  color: var(--fg-heading);
}
.marketplace-catalogs h2 {
  font-size: var(--font-size-section-title);
}
.marketplace-catalogs h3 {
  font-size: var(--font-size-card-title);
}
.marketplace-catalogs__intro {
  padding: var(--space-4) var(--space-5);
  border: var(--border-width) solid
    color-mix(in srgb, var(--entity-data-domain-color) 35%, var(--border-default));
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--entity-data-domain-background) 30%, var(--bg-surface));
}
.marketplace-catalogs__intro h3 {
  font-size: var(--font-size-section-title);
}
.marketplace-catalogs__steps strong {
  font-size: var(--font-size-body);
}
.marketplace-catalogs__intro-layout {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-5);
  margin-bottom: var(--space-4);
}
.marketplace-catalogs__intro p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.marketplace-catalogs__icon {
  display: flex;
  align-items: center;
  position: relative;
  width: var(--space-10);
  height: var(--space-9);
  border-inline-end: var(--border-width) solid
    color-mix(in srgb, var(--entity-data-domain-color) 35%, var(--border-default));
  color: var(--entity-data-domain-color);
}
.marketplace-catalogs__icon svg:last-child {
  position: absolute;
  inset-inline-start: var(--space-5);
  bottom: var(--space-2);
  background: var(--bg-surface);
}
.marketplace-catalogs__steps {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  list-style: none;
  margin: var(--space-4) 0 0;
  padding: 0;
}
.marketplace-catalogs__steps li {
  padding-inline: var(--space-6);
  border-inline-start: var(--border-width) solid
    color-mix(in srgb, var(--entity-data-domain-color) 35%, var(--border-default));
}
.marketplace-catalogs__steps li:first-child {
  padding-inline-start: 0;
  border: 0;
}
.marketplace-catalogs__steps li:last-child {
  padding-inline-end: 0;
}
.marketplace-catalogs__destinations.source-card {
  padding: 0;
}
.marketplace-catalogs__toolbar,
.marketplace-catalogs__footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-5);
}
.marketplace-catalogs__availability {
  margin-inline-start: auto;
}
.marketplace-catalogs__toolbar button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.marketplace-catalogs__toolbar button,
.marketplace-catalogs__footer button {
  min-height: var(--space-7);
  padding-block: var(--space-2);
  font-size: var(--font-size-small);
}
/* Compact desktop rows keep catalog destinations easy to review together. */
.marketplace-catalogs__table :deep(.catalog-picker__trigger) {
  min-height: var(--space-6);
  font-size: var(--font-size-small);
}
.marketplace-catalogs small {
  color: var(--fg-muted);
}
.marketplace-catalogs__dot {
  display: inline-block;
  margin-inline-end: var(--space-2);
  width: var(--space-2);
  height: var(--space-2);
  border-radius: 50%;
  background: var(--status-success);
}
.marketplace-catalogs__filter {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: min(100%, 282px);
  min-height: var(--space-7);
  padding: 0 var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-muted);
}
.marketplace-catalogs__filter:focus-within {
  outline: 2px solid var(--focus-ring);
}
.marketplace-catalogs__filter input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
}
.marketplace-catalogs__table {
  border-collapse: collapse;
  table-layout: fixed;
  width: 100%;
}
.marketplace-catalogs__table th,
.marketplace-catalogs__table td {
  border-top: 1px solid var(--border-default);
  padding: var(--space-1) var(--space-4);
  text-align: start;
  overflow-wrap: anywhere;
}
.marketplace-catalogs__table th:first-child {
  width: 25%;
  padding-inline-start: var(--space-5);
}
.marketplace-catalogs__table th:last-child,
.marketplace-catalogs__table td:last-child {
  padding-inline-end: var(--space-5);
}
.marketplace-catalogs__table thead th {
  padding-block: var(--space-2);
  background: var(--bg-canvas);
}
.marketplace-catalogs__table th small {
  display: block;
  margin-top: var(--space-1);
  font-weight: normal;
}
.marketplace-catalogs__footer {
  border-top: 1px solid var(--border-default);
}
.marketplace-catalogs__footer button {
  margin-inline-start: auto;
}
.marketplace-catalogs__notice {
  margin: var(--space-3) var(--space-5);
}
/* A connection issue spans the page instead of appearing inside an unusable destinations card. */
.marketplace-catalogs > .marketplace-catalogs__notice {
  margin: 0;
}
.marketplace-catalogs__mobile-label {
  display: none;
}
@media (width <= 48rem) {
  .marketplace-catalogs__intro-layout {
    grid-template-columns: 1fr;
  }
  .marketplace-catalogs__icon {
    border: 0;
  }
  .marketplace-catalogs__steps {
    grid-template-columns: 1fr;
    gap: var(--space-4);
  }
  .marketplace-catalogs__steps li {
    border: 0;
    padding: 0;
  }
}
@media (width <= 660px) {
  .marketplace-catalogs__availability {
    margin-inline-start: 0;
  }
  .marketplace-catalogs__table :deep(.catalog-picker__trigger) {
    min-height: var(--form-select-height);
  }
  .marketplace-catalogs__table,
  .marketplace-catalogs__table tbody,
  .marketplace-catalogs__table tr,
  .marketplace-catalogs__table td,
  .marketplace-catalogs__table tbody th:first-child {
    display: block;
    width: 100%;
  }
  .marketplace-catalogs__table thead {
    display: none;
  }
  .marketplace-catalogs__table td {
    border: 0;
    padding-inline: var(--space-5);
  }
  .marketplace-catalogs__mobile-label {
    display: block;
    margin-bottom: var(--space-1);
    color: var(--fg-muted);
  }
}
</style>
