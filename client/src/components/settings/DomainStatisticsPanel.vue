<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { ChartNoAxesCombined, RefreshCw } from '@lucide/vue';
import { getDomainStatistics } from '../../services/domainStatistics';
import type { DomainStatisticsOverview } from '../../services/generated/domain_statistics_overview';

// This panel owns its snapshot; reopening it fetches the latest domain inventory.
const snapshot = ref<DomainStatisticsOverview | null>(null);
const loading = ref(false);
const error = ref('');
let active = true;
const metrics = [
  { key: 'users', label: 'Users' },
  { key: 'data_products', label: 'Data Products' },
  { key: 'use_cases', label: 'Use Cases' },
  { key: 'glossaries', label: 'Glossaries' },
  { key: 'business_terms', label: 'Business Terms' },
  { key: 'data_use_contracts', label: 'Data Use Contracts' },
] as const;
const domainNames = computed(
  () => new Map(snapshot.value?.domains.map((row) => [row.id, row.name])),
);
onMounted(() => void refresh());
onBeforeUnmount(() => {
  // Ignore late responses after the administrator leaves this settings section.
  active = false;
});
async function refresh() {
  // Retain the previous inventory on failure and explicitly mark it as out of date.
  if (loading.value) return;
  loading.value = true;
  try {
    const result = await getDomainStatistics();
    if (!active) return;
    snapshot.value = result;
    error.value = '';
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error ? caught.message : 'Domain statistics could not be loaded.';
  } finally {
    if (active) loading.value = false;
  }
}
</script>

<template>
  <section class="domain-statistics" aria-labelledby="domain-statistics-title" :aria-busy="loading">
    <header class="statistics-heading">
      <span class="statistics-icon"><ChartNoAxesCombined aria-hidden="true" /></span>
      <div>
        <h3 id="domain-statistics-title">Domain statistics</h3>
        <p>Explore the people and catalogue across all data domains.</p>
      </div>
      <button
        class="button button-secondary statistics-refresh"
        type="button"
        :disabled="loading"
        @click="refresh"
      >
        <RefreshCw aria-hidden="true" /> {{ loading ? 'Refreshing…' : 'Refresh statistics' }}
      </button>
    </header>
    <p v-if="loading" role="status">Loading domain statistics…</p>
    <div v-if="error" class="statistics-error" role="alert">
      <p>{{ error }}</p>
      <p v-if="snapshot">The last successful snapshot is shown. These counts may be out of date.</p>
      <button class="button button-secondary" type="button" :disabled="loading" @click="refresh">
        Retry statistics
      </button>
    </div>
    <template v-if="snapshot">
      <section aria-labelledby="statistics-totals-title" class="statistics-section">
        <div class="statistics-section-heading">
          <h4 id="statistics-totals-title">Across all domains</h4>
          <span>{{ snapshot.domains.length.toLocaleString() }} domains</span>
        </div>
        <div class="statistics-totals">
          <article v-for="metric in metrics" :key="metric.key" class="card card--compact">
            <p>{{ metric.label }}</p>
            <strong>{{ snapshot.totals[metric.key].toLocaleString() }}</strong>
          </article>
        </div>
      </section>
      <section aria-labelledby="statistics-domains-title" class="statistics-section">
        <h4 id="statistics-domains-title">By domain</h4>
        <p v-if="!snapshot.domains.length" class="statistics-empty">
          No domains yet. Statistics will appear here when domains are created.
        </p>
        <table v-else class="statistics-table">
          <caption class="sr-only">
            Inventory directly assigned to each domain
          </caption>
          <thead>
            <tr>
              <th scope="col">Domain</th>
              <th v-for="metric in metrics" :key="metric.key" scope="col">{{ metric.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="domain in snapshot.domains" :key="domain.id">
              <th scope="row">
                {{ domain.name
                }}<span v-if="domain.parent_domain_id" class="statistics-parent"
                  >In {{ domainNames.get(domain.parent_domain_id) }}</span
                >
              </th>
              <td v-for="metric in metrics" :key="metric.key">
                <span class="statistics-mobile-label" aria-hidden="true">{{ metric.label }}</span
                >{{ domain[metric.key].toLocaleString() }}
              </td>
            </tr>
          </tbody>
        </table>
      </section>
      <aside class="card card--compact statistics-notes" aria-label="How statistics are counted">
        <h4>How we count</h4>
        <p>
          Users are domain owners and people with domain responsibilities, counted once per domain
          and once in the overall total. Accounts without a domain assignment are excluded.
        </p>
        <p>
          All lifecycle states are included, including private glossaries, drafts and archived
          terms. Business Terms are counted once, excluding revision history. Contracts are counted
          in their Use Case’s domain.
        </p>
        <p>Each domain shows its own inventory; child domains are listed separately.</p>
      </aside>
      <p class="statistics-checked">
        Last checked {{ new Date(snapshot.checked_at).toLocaleString() }}. Refresh to see the latest
        counts.
      </p>
    </template>
  </section>
</template>

<style scoped>
/* Keep the inventory aligned with the existing settings cards and shared theme. */
h3,
h4,
p {
  margin: 0;
}
h3 {
  font-size: var(--font-size-card-title);
}
h4 {
  font-size: var(--font-size-body);
}
p {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.statistics-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.statistics-heading > div {
  flex: 1;
  min-width: 0;
}
.statistics-heading p {
  color: var(--fg-secondary);
  margin-top: var(--space-1);
}
.statistics-icon {
  display: grid;
  place-items: center;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  flex-shrink: 0;
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.statistics-refresh {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}
.statistics-refresh svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.statistics-section {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}
.statistics-section-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.statistics-section-heading span,
.statistics-parent,
.statistics-notes p,
.statistics-checked {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.statistics-totals {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.statistics-totals .card {
  gap: var(--space-1);
}
.statistics-totals p {
  color: var(--fg-secondary);
}
.statistics-totals strong {
  color: var(--fg-heading);
  font-size: var(--font-size-page-title);
  line-height: var(--line-height-heading);
}
.statistics-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--font-size-small);
  table-layout: fixed;
}
.statistics-table th,
.statistics-table td {
  padding: var(--space-3) var(--space-2);
  border-bottom: var(--border-width) solid var(--border-default);
  text-align: right;
  overflow-wrap: anywhere;
  vertical-align: middle;
}
.statistics-table thead {
  background: var(--bg-subtle);
}
.statistics-table thead th {
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
}
.statistics-table th:first-child {
  width: 25%;
  text-align: left;
}
.statistics-table tbody th {
  font-weight: var(--font-weight-semibold);
}
.statistics-table td {
  font-variant-numeric: tabular-nums;
}
.statistics-parent {
  display: block;
  margin-top: var(--space-1);
}
.statistics-mobile-label {
  display: none;
}
.statistics-empty {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
}
.statistics-notes {
  gap: var(--space-2);
}
.statistics-error {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--status-danger);
  border-radius: var(--radius-md);
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
@media (width <= 1000px) {
  /* Reflow each domain into a labelled inventory card on tablets and phones. */
  .statistics-table,
  .statistics-table tbody {
    display: block;
  }
  .statistics-table thead {
    display: none;
  }
  .statistics-table tbody {
    display: grid;
    gap: var(--space-3);
  }
  .statistics-table tr {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--space-3);
    padding: var(--space-4);
    border: var(--border-width) solid var(--border-default);
    border-radius: var(--radius-card);
  }
  .statistics-table th:first-child {
    width: auto;
    grid-column: 1 / -1;
    padding: 0;
    border: 0;
  }
  .statistics-table td {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: 0;
    border: 0;
    text-align: left;
  }
  .statistics-mobile-label {
    display: block;
    color: var(--fg-secondary);
    font-size: var(--font-size-caption);
  }
}
@media (width <= 450px) {
  .statistics-totals,
  .statistics-table tr {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .statistics-refresh {
    width: 100%;
  }
}
</style>
