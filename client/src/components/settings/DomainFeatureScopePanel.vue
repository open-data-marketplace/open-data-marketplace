<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { ChevronRight, Info, LockKeyhole, SlidersHorizontal } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import {
  getDomainFeatureScopes,
  saveDomainFeatureScopes,
} from '../../services/domainFeatureScopes';
import type { DomainFeatureScopeRead } from '../../services/generated/domain_feature_scope_read';
import { setApplicationExperiences } from '../../services/experienceState';
import type { ExperienceScopesRead } from '../../services/generated/experience_scopes_read';
import type { ApplicationFeatureScopeRead } from '../../services/generated/application_feature_scope_read';
import type { FeatureScopeValues } from '../../services/generated/feature_scope_values';

// Each switch permits contributions while catalogue browsing remains available.
const groups = [
  {
    key: 'catalogue_foundation_enabled',
    label: 'Catalog foundation',
    description:
      'Source System scanning, Data Assets, lineage, Asset ownership, classifications and tags. Data Domains provide the scope for these contributions.',
  },
  {
    key: 'glossary_business_terms_enabled',
    label: 'Glossary and business terms',
    description: 'Glossaries and Business Terms, including their mappings to Data Assets.',
  },
  {
    key: 'delivery_consumption_enabled',
    label: 'Delivery and consumption',
    description: 'Use Cases, Data Products and Data Use Contracts.',
  },
  {
    key: 'business_logical_modelling_enabled',
    label: 'Business and logical modelling',
    description:
      'Collections, Business Objects, Business Attributes, Critical Data Elements, Logical Data Models and their mappings to physical Data Assets.',
  },
  {
    key: 'quality_remediation_enabled',
    label: 'Data quality & remediation',
    description:
      'Data Quality checks and results, Business Rules, Data Issue management and reporting from other pages.',
  },
] as const satisfies readonly {
  key: keyof FeatureScopeValues;
  label: string;
  description: string;
}[];
const rows = ref<DomainFeatureScopeRead[]>([]);
const saved = ref<DomainFeatureScopeRead[]>([]);
const application = ref<ApplicationFeatureScopeRead | null>(null);
const savedApplication = ref<ApplicationFeatureScopeRead | null>(null);
const search = ref('');
const filter = ref('all');
const loading = ref(true);
const busy = ref(false);
const ready = ref(false);
const error = ref('');
const success = ref('');
let active = true;
const emit = defineEmits<{ busy: [value: boolean] }>();
const defaults = (): FeatureScopeValues => {
  // Resets always enable every group independently of a parent domain's configuration.
  return {
    catalogue_foundation_enabled: true,
    quality_remediation_enabled: true,
    business_logical_modelling_enabled: true,
    delivery_consumption_enabled: true,
    glossary_business_terms_enabled: true,
  };
};
const customized = (row: DomainFeatureScopeRead) => {
  // Derive the label from the draft, so pending resets are reflected immediately.
  return groups.some((group) => !row.settings[group.key]);
};
const guard = useUnsavedChanges(
  () => [application.value?.settings, rows.value.map((row) => [row.domain_id, row.settings])],
  {
    ready: () => ready.value,
    busy: () => busy.value,
  },
);
const names = computed(() => new Map(rows.value.map((row) => [row.domain_id, row.name])));
const customizedCount = computed(() => rows.value.filter(customized).length);
const visibleRows = computed(() =>
  rows.value.filter(
    (row) =>
      row.name.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) &&
      (filter.value !== 'customized' || customized(row)),
  ),
);
const changes = computed(() =>
  rows.value.filter((row) => {
    // Only changed domains are submitted; unrelated administrators' work remains untouched.
    const previous = saved.value.find((item) => item.domain_id === row.domain_id);
    return (
      previous && groups.some((group) => previous.settings[group.key] !== row.settings[group.key])
    );
  }),
);
const applicationChanged = computed(() =>
  groups.some(
    (group) =>
      application.value?.settings[group.key] !== savedApplication.value?.settings[group.key],
  ),
);
const hasChanges = computed(() => applicationChanged.value || changes.value.length > 0);
const applicationCustomized = computed(() =>
  groups.some((group) => application.value?.settings[group.key] === false),
);
function replace(values: ExperienceScopesRead) {
  // Keep independent saved and editable copies so Cancel restores the acknowledged server state.
  saved.value = values.domains.map((row) => ({ ...row, settings: { ...row.settings } }));
  rows.value = values.domains.map((row) => ({ ...row, settings: { ...row.settings } }));
  savedApplication.value = { ...values.application, settings: { ...values.application.settings } };
  application.value = { ...values.application, settings: { ...values.application.settings } };
}
function restoreDefaults() {
  // A bulk reset stages the application switches and all per-domain switches together.
  if (application.value) application.value.settings = defaults();
  rows.value.forEach(reset);
}
async function load() {
  // Loading errors never masquerade as an empty installation or enabled settings.
  loading.value = true;
  error.value = '';
  try {
    const values = await getDomainFeatureScopes();
    if (!active) return;
    replace(values);
    setApplicationExperiences(values.application.settings);
    ready.value = true;
    await nextTick();
    guard.markSaved();
  } catch (cause) {
    if (active)
      error.value = cause instanceof Error ? cause.message : 'Feature scope could not be loaded.';
  } finally {
    if (active) loading.value = false;
  }
}
function reset(row: DomainFeatureScopeRead) {
  // A reset is a draft until Save changes, just like an individual switch edit.
  row.settings = defaults();
  success.value = '';
}
function cancel() {
  // Cancel discards local edits without writing configuration or audit receipts.
  if (savedApplication.value)
    replace({ application: savedApplication.value, domains: saved.value });
  error.value = '';
  success.value = '';
  guard.markSaved();
}
async function save() {
  // Disable duplicate saves and preserve the full draft on validation, conflict or network failures.
  if (busy.value || !hasChanges.value) return;
  busy.value = true;
  emit('busy', true);
  error.value = '';
  success.value = '';
  try {
    const values = await saveDomainFeatureScopes({
      ...(applicationChanged.value && application.value ? { application: application.value } : {}),
      changes: changes.value.map((row) => ({
        domain_id: row.domain_id,
        version: row.version,
        settings: row.settings,
      })),
    });
    if (!active) return;
    replace(values);
    setApplicationExperiences(values.application.settings);
    guard.markSaved();
    window.dispatchEvent(new Event('contributions-changed'));
    localStorage.setItem('marketplace-contributions-changed', String(Date.now()));
    success.value = 'Experience settings saved.';
  } catch (cause) {
    if (active)
      error.value = cause instanceof Error ? cause.message : 'Feature scope could not be saved.';
  } finally {
    busy.value = false;
    emit('busy', false);
  }
}
function reload() {
  // Conflict recovery requires an explicit discard decision before replacing unsaved settings.
  void guard.confirm(() => void load());
}
defineExpose({ runLeave: guard.run });
onMounted(() => void load());
onBeforeUnmount(() => {
  // A late response must not update a different settings section after navigation.
  active = false;
});
</script>

<template>
  <section class="feature-scope" aria-labelledby="feature-scope-title" :aria-busy="loading || busy">
    <header class="feature-scope__heading">
      <SlidersHorizontal aria-hidden="true" />
      <div>
        <h3 id="feature-scope-title">Domain feature scope</h3>
        <p>Manage experience availability across the application and by data domain.</p>
      </div>
      <span v-if="ready" class="feature-scope__counts"
        >{{ rows.length }} domains · {{ customizedCount }} customized</span
      >
    </header>
    <div class="feature-scope__notice">
      <Info aria-hidden="true" />
      <div>
        <strong>Application-wide switches take precedence over domain settings.</strong>
        <div>
          Turning an experience off hides it across the application. Saved domain settings are
          restored when it is turned back on.
        </div>
      </div>
    </div>

    <p v-if="loading" role="status">Loading domain feature scope…</p>
    <div v-if="error" role="alert" class="feature-scope__error">
      <p>{{ error }}</p>
      <button
        class="button button-secondary"
        type="button"
        :disabled="busy || loading"
        @click="reload"
      >
        {{ ready ? 'Reload settings' : 'Retry' }}
      </button>
    </div>
    <p v-if="success" role="status">{{ success }}</p>
    <template v-if="ready">
      <div class="feature-scope__toolbar">
        <MarketplaceSearchField
          id="feature-scope-search"
          v-model="search"
          class="feature-scope__search"
          label="Search domains"
          placeholder="Search domains"
          compact
        />
        <AppSelect
          id="feature-scope-filter"
          label="Filter domains"
          label-hidden
          v-model="filter"
          aria-label="Filter domains"
          :options="[
            { value: 'all', label: 'All domains' },
            { value: 'customized', label: 'Customized only' },
          ]"
        />
        <div class="feature-scope__legend" aria-label="Switch states">
          <span
            ><span class="feature-scope__legend-switch is-enabled" aria-hidden="true"></span
            >Enabled</span
          >
          <span><span class="feature-scope__legend-switch" aria-hidden="true"></span>Disabled</span>
        </div>
      </div>
      <p v-if="!rows.length">
        No domains yet. Create a Data Domain to configure its feature scope.
      </p>
      <p v-else-if="!visibleRows.length">No matching domains. Try another search or filter.</p>
      <div
        v-if="application"
        class="feature-scope__table-wrap"
        role="region"
        aria-label="Domain feature groups"
        tabindex="0"
      >
        <table class="feature-scope__table">
          <thead>
            <tr>
              <th scope="col">Data domain</th>
              <th v-for="group in groups" :key="group.key" scope="col">
                <abbr :title="group.description">{{ group.label }}</abbr>
              </th>
              <th scope="col"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr class="feature-scope__application">
              <th scope="row">
                <strong>Application-wide</strong>
                <span class="feature-scope__badge">All domains</span>
              </th>
              <td v-for="group in groups" :key="group.key">
                <label class="feature-scope__toggle">
                  <input
                    v-model="application.settings[group.key]"
                    type="checkbox"
                    role="switch"
                    :disabled="busy || loading"
                    :aria-label="`${group.label} application-wide`"
                    @change="success = ''"
                  />
                  <span class="feature-scope__track" aria-hidden="true"></span>
                </label>
                <small
                  v-if="application.settings[group.key] === false"
                  class="feature-scope__metadata"
                  >Off everywhere</small
                >
              </td>
              <td></td>
            </tr>
            <tr v-for="row in visibleRows" :key="row.domain_id">
              <th scope="row">
                <strong>{{ row.name }}</strong
                ><span
                  v-if="row.parent_domain_id && names.has(row.parent_domain_id)"
                  class="feature-scope__metadata"
                  >In {{ names.get(row.parent_domain_id) }}</span
                ><span
                  class="feature-scope__badge"
                  :class="{ 'feature-scope__badge--customized': customized(row) }"
                  >{{ customized(row) ? 'Customized' : 'Default' }}</span
                >
              </th>
              <td v-for="group in groups" :key="group.key">
                <span
                  v-if="application.settings[group.key] === false"
                  class="feature-scope__locked"
                >
                  <LockKeyhole aria-hidden="true" /> Disabled globally
                </span>
                <label v-else class="feature-scope__toggle"
                  ><input
                    v-model="row.settings[group.key]"
                    type="checkbox"
                    role="switch"
                    :disabled="busy || loading"
                    :aria-label="`${group.label} for ${row.name}`"
                    @change="success = ''" /><span
                    class="feature-scope__track"
                    aria-hidden="true"
                  ></span
                ></label>
              </td>
              <td>
                <button
                  v-if="customized(row)"
                  class="text-link"
                  type="button"
                  :disabled="busy || loading"
                  :aria-label="`Restore defaults for ${row.name}`"
                  @click="reset(row)"
                >
                  Reset
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <details class="feature-scope__groups">
        <summary>
          <ChevronRight aria-hidden="true" />
          <span
            ><strong>What's included in each experience group?</strong>
            <small
              >See which capabilities are part of each experience group and how they affect the
              available functionality.</small
            ></span
          >
        </summary>
        <dl>
          <template v-for="group in groups" :key="group.key"
            ><dt>{{ group.label }}</dt>
            <dd>{{ group.description }}</dd></template
          >
        </dl>
        <p>
          Domain identity, ownership and administration remain available. Child domains do not
          inherit these settings.
        </p>
      </details>
      <footer class="feature-scope__footer">
        <button
          class="text-link"
          type="button"
          :disabled="busy || loading || (!customizedCount && !applicationCustomized)"
          @click="restoreDefaults"
        >
          Restore all defaults</button
        ><span v-if="applicationChanged" class="feature-scope__pending"
          >Unsaved application settings</span
        ><span v-if="changes.length" class="feature-scope__pending"
          >{{ changes.length }} unsaved {{ changes.length === 1 ? 'domain' : 'domains' }}</span
        ><button
          class="button button-secondary"
          type="button"
          :disabled="busy || loading || !hasChanges"
          @click="cancel"
        >
          Cancel</button
        ><button
          class="button button-primary"
          type="button"
          :disabled="busy || loading || !hasChanges"
          @click="save"
        >
          {{ busy ? 'Saving…' : 'Save changes' }}
        </button>
      </footer>
    </template>
  </section>
</template>

<style scoped>
/* Keep the existing Settings shell intact; only the configuration workspace receives this treatment. */
.feature-scope {
  --feature-scope-accent: var(--data-product-publication-accent);
  --feature-scope-label: var(--brand-text);

  display: grid;
  align-content: start;
  gap: var(--space-4);
  min-width: 0;
}
h3,
p,
dl,
dd {
  margin: 0;
}
h3 {
  font-size: var(--font-size-card-title);
}
.feature-scope__heading,
.feature-scope__notice,
.feature-scope__toolbar,
.feature-scope__footer {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.feature-scope__heading > svg {
  flex-shrink: 0;
  width: var(--space-6);
  height: var(--space-6);
  color: var(--fg-heading);
}
.feature-scope__heading > div {
  flex: 1;
  min-width: 0;
}
.feature-scope__heading p,
.feature-scope__counts,
.feature-scope__metadata,
.feature-scope__legend,
.feature-scope__pending {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.feature-scope__counts {
  margin-left: auto;
  white-space: nowrap;
}
.feature-scope__notice,
.feature-scope__groups {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--standard-action-hover-background);
  font-size: var(--font-size-caption);
}
.feature-scope__notice {
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  color: var(--fg-secondary);
}
.feature-scope__notice strong {
  color: var(--fg-heading);
}
.feature-scope__notice > svg {
  flex-shrink: 0;
  width: var(--space-4);
  height: var(--space-4);
}
.feature-scope__toolbar {
  flex-wrap: wrap;
}
.feature-scope__search {
  flex: 1 1 var(--layout-sidebar-filter);
  max-width: var(--layout-sidebar-expanded);
}
.feature-scope__toolbar :deep(.app-select__trigger),
.feature-scope__search {
  min-height: var(--space-7);
}
.feature-scope__legend,
.feature-scope__legend > span {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.feature-scope__legend {
  gap: var(--space-4);
  margin-left: auto;
  white-space: nowrap;
}
.feature-scope__legend-switch {
  position: relative;
  width: var(--space-5);
  height: var(--space-3);
  border: var(--border-width) solid var(--fg-muted);
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--fg-secondary) 30%, var(--bg-surface));
}
.feature-scope__legend-switch::after {
  position: absolute;
  top: var(--border-width);
  left: var(--border-width);
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--neutral-000);
  content: '';
}
.feature-scope__legend-switch.is-enabled {
  border-color: var(--feature-scope-accent);
  background: var(--feature-scope-accent);
}
.feature-scope__legend-switch.is-enabled::after {
  right: var(--border-width);
  left: auto;
}
.feature-scope__table-wrap {
  overflow-x: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.feature-scope__table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: var(--font-size-caption);
}
.feature-scope__table th,
.feature-scope__table td {
  padding: var(--space-1) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-default);
  text-align: center;
  vertical-align: middle;
}
.feature-scope__table thead {
  background: var(--standard-action-hover-background);
}
.feature-scope__table thead th {
  padding-block: var(--space-3);
  font-weight: var(--font-weight-semibold);
}
.feature-scope__table th:first-child {
  min-width: var(--table-action-width);
  text-align: left;
}
.feature-scope__table th:last-child,
.feature-scope__table td:last-child {
  width: var(--space-9);
  text-align: right;
}
.feature-scope__table tbody th {
  padding-block: var(--space-2);
}
/* Keep the application controls distinct from the per-domain switches they override. */
.feature-scope__table .feature-scope__application,
.feature-scope__table .feature-scope__application > th:first-child,
.feature-scope__notice {
  background: color-mix(in srgb, var(--feature-scope-accent) 9%, var(--bg-surface));
}
.feature-scope__locked {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  color: var(--fg-secondary);
}
.feature-scope__locked svg {
  flex-shrink: 0;
  width: var(--space-3);
  height: var(--space-3);
}
.feature-scope__table tbody th strong {
  display: block;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.feature-scope__table tbody tr:nth-child(even) {
  background: color-mix(in srgb, var(--standard-action-hover-background) 65%, var(--bg-surface));
}
.feature-scope__table tbody tr:hover {
  background: color-mix(in srgb, var(--feature-scope-accent) 5%, var(--bg-surface));
}
.feature-scope__table tbody tr:last-child > * {
  border-bottom: 0;
}
.feature-scope__table abbr {
  text-decoration: none;
}
.feature-scope__metadata {
  display: block;
  font-weight: normal;
}
.feature-scope__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--standard-action-hover-background);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: normal;
  line-height: var(--line-height-body);
}
.feature-scope__badge--customized {
  background: color-mix(in srgb, var(--feature-scope-accent) 12%, var(--bg-surface));
  color: var(--feature-scope-label);
}
/* Preserve native checkbox behavior and its labels while exposing a generous switch hit area. */
.feature-scope__toggle {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: var(--form-select-height);
  min-height: var(--form-select-height);
  cursor: pointer;
}
.feature-scope__toggle input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}
.feature-scope__track {
  position: relative;
  width: calc(var(--space-5) + var(--space-3) + 2 * var(--border-width));
  height: calc(var(--space-4) + var(--space-1) + 2 * var(--border-width));
  border: var(--border-width) solid var(--fg-muted);
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--fg-secondary) 30%, var(--bg-surface));
  pointer-events: none;
  transition:
    background var(--motion),
    border-color var(--motion);
}
.feature-scope__track::after {
  position: absolute;
  top: calc(var(--space-1) / 2);
  left: calc(var(--space-1) / 2);
  width: var(--space-4);
  height: var(--space-4);
  border-radius: var(--radius-pill);
  background: var(--neutral-000);
  box-shadow: var(--shadow-xs);
  content: '';
  transition: transform var(--motion);
}
.feature-scope__toggle input:checked + .feature-scope__track {
  border-color: var(--feature-scope-accent);
  background: var(--feature-scope-accent);
}
.feature-scope__toggle input:checked + .feature-scope__track::after {
  transform: translateX(var(--space-4));
}
.feature-scope__toggle input:focus-visible + .feature-scope__track {
  outline: var(--focus-width) solid var(--feature-scope-label);
  outline-offset: var(--focus-width);
}
.feature-scope__toggle input:disabled {
  cursor: not-allowed;
}
.feature-scope__toggle input:disabled + .feature-scope__track {
  opacity: 0.45;
}
.feature-scope__groups summary {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  cursor: pointer;
  list-style: none;
}
.feature-scope__groups summary::-webkit-details-marker {
  display: none;
}
.feature-scope__groups summary > svg {
  flex-shrink: 0;
  width: var(--space-4);
  height: var(--space-4);
  transition: transform var(--motion);
}
.feature-scope__groups[open] summary > svg {
  transform: rotate(90deg);
}
.feature-scope__groups summary strong,
.feature-scope__groups summary small {
  display: block;
}
.feature-scope__groups summary small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.feature-scope__groups dl {
  display: grid;
  gap: var(--space-2);
  margin: 0 var(--space-3) var(--space-3);
}
.feature-scope__groups dt {
  font-weight: var(--font-weight-semibold);
}
.feature-scope__groups dd,
.feature-scope__groups > p {
  color: var(--fg-secondary);
}
.feature-scope__groups > p {
  margin: var(--space-3);
}
.feature-scope__footer {
  flex-wrap: wrap;
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.feature-scope__footer > :first-child {
  margin-right: auto;
}
.feature-scope__footer .text-link,
.feature-scope__table .text-link {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.feature-scope__footer .button {
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-4);
  font-size: var(--font-size-caption);
}
/* Use the existing contrast-safe orange action palette for text; bright orange marks switch states. */
.feature-scope__footer .button-primary:not(:disabled) {
  border-color: var(--brand-action);
  background: var(--brand-action);
  color: var(--action-text);
}
.feature-scope__footer .button-primary:hover:not(:disabled) {
  border-color: var(--brand-action-hover);
  background: var(--brand-action-hover);
}
.feature-scope__error {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  color: var(--status-danger);
}
:global([data-theme='dark'] .feature-scope) {
  /* Orange text and focus rings need the existing lighter brand role on dark surfaces. */
  --feature-scope-label: var(--brand-text-dark);
}
@media (width <= 48rem) {
  /* Keep every group reachable through contained scrolling; preserve the surrounding Settings layout. */
  .feature-scope__table {
    min-width: 48rem;
  }
  /* Keep the accountable Data Domain visible beside the switches as the matrix scrolls. */
  .feature-scope__table th:first-child {
    position: sticky;
    z-index: 1;
    inset-inline-start: 0;
    border-inline-end: var(--border-width) solid var(--border-default);
    background-color: var(--bg-surface);
  }
  .feature-scope__table thead th:first-child {
    background-color: var(--standard-action-hover-background);
  }
  .feature-scope__heading {
    flex-wrap: wrap;
  }
  .feature-scope__counts {
    flex-basis: 100%;
    margin-left: 0;
  }
  .feature-scope__legend {
    margin-left: 0;
  }
  .feature-scope__footer > :first-child {
    flex-basis: 100%;
    text-align: left;
  }
  .feature-scope__pending {
    flex-basis: 100%;
  }
}
@media (prefers-reduced-motion: reduce) {
  .feature-scope__track,
  .feature-scope__track::after,
  .feature-scope__groups summary > svg {
    transition: none;
  }
}
</style>
