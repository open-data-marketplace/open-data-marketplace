<script setup lang="ts">
import { Database, Plus } from '@lucide/vue';
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { ApiError } from '../../services/auth';
import {
  breakSodaCatalogMapping,
  getSodaCatalogMapping,
  getSodaDatasources,
  getSodaUnityTargets,
  previewSodaCatalogMapping,
  saveSodaCatalogMapping,
} from '../../services/sodaMappings';
import type { SodaCatalogChoice } from '../../services/generated/soda_catalog_choice';
import type { SodaCatalogMappingDraft } from '../../services/generated/soda_catalog_mapping_draft';
import type { SodaCatalogMappingRead } from '../../services/generated/soda_catalog_mapping_read';
import type { SodaCatalogSelection } from '../../services/generated/soda_catalog_selection';
import type { SodaDatasourceOption } from '../../services/generated/soda_datasource_option';
import type { SodaUnityTarget } from '../../services/generated/soda_unity_target';
import type { SourceSystemConnectionRead } from '../../services/generated/source_system_connection_read';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import SodaCatalogPicker from './SodaCatalogPicker.vue';
import SodaMappingActions from './SodaMappingActions.vue';

const props = defineProps<{ connection: SourceSystemConnectionRead }>();
const emit = defineEmits<{ saved: [] }>();
const persisted = ref<SodaCatalogMappingRead>();
const targets = ref<SodaCatalogSelection[]>([]);
const connections = ref<SodaUnityTarget[]>([]);
const datasourceIds = ref<string[]>([]);
const datasources = ref<SodaDatasourceOption[]>();
const datasourceSearch = ref('');
const adding = ref(false);
const picker = ref<SodaCatalogSelection>();
const loading = ref(false);
const sourcesLoading = ref(false);
const saving = ref(false);
const testing = ref(false);
const loadError = ref('');
const sourceError = ref('');
const mappingError = ref('');
const saved = ref(false);
const removed = ref(false);
const preview = ref<SodaDatasourceOption[]>();
const validated = ref(false);
let pickerOpener: HTMLElement | null = null;
const guard = useUnsavedChanges(() => [targets.value, datasourceIds.value], {
  ready: () => !!persisted.value,
  busy: () => saving.value,
});
const id = computed(() => props.connection.source_system_id);
const registered = computed(() => new Map(connections.value.map((target) => [target.id, target])));
const available = computed(() =>
  connections.value
    .filter((target) => !targets.value.some((current) => current.source_system_id === target.id))
    .map((target) => ({ value: target.id, label: target.name })),
);
const selectedCount = computed(() =>
  targets.value.reduce((sum, target) => sum + target.catalogs.length, 0),
);
const hasStale = computed(() =>
  targets.value.some(
    (target) =>
      !registered.value.has(target.source_system_id) ||
      target.catalogs.some((catalog) => catalog.available === false),
  ),
);
const reservations = computed(
  () =>
    new Map(
      targets.value
        .filter((target) => target.source_system_id !== picker.value?.source_system_id)
        .flatMap((target) =>
          target.catalogs.map((catalog) => [catalog.normalized_name, target.name] as const),
        ),
    ),
);
const rows = computed(() => {
  const known = new Map((datasources.value ?? []).map((row) => [row.id, row]));
  const stored = new Map(persisted.value?.results.map((row) => [row.id, row]));
  // Keep saved choices visible so an unselection can be undone without reading Soda.
  for (const id of new Set([...(persisted.value?.datasource_ids ?? []), ...datasourceIds.value])) {
    if (!known.has(id))
      known.set(id, stored.get(id) ?? { id, name: id, label: 'Saved datasource' });
  }
  const query = datasourceSearch.value.trim().toLocaleLowerCase();
  return [...known.values()].filter((row) =>
    `${row.name} ${row.label}`.toLocaleLowerCase().includes(query),
  );
});
const liveDatasourceIds = computed(() => new Set(datasources.value?.map((row) => row.id)));
const results = computed(
  () => preview.value ?? (guard.dirty.value ? [] : (persisted.value?.results ?? [])),
);
const mappedCount = computed(
  () => results.value.filter((row) => row.mapping_status === 'mapped').length,
);
const outOfDate = computed(() => guard.dirty.value && !preview.value && validated.value);
const blocked = computed(() => saving.value || testing.value || loading.value);
const canValidateMapping = computed(
  () =>
    !blocked.value &&
    !hasStale.value &&
    props.connection.credentials_configured &&
    selectedCount.value > 0 &&
    datasourceIds.value.length > 0,
);
const canSaveMapping = computed(
  () =>
    canValidateMapping.value ||
    (guard.dirty.value &&
      !blocked.value &&
      !hasStale.value &&
      ((datasourceIds.value.length === 0 && !!persisted.value?.datasource_ids.length) ||
        (selectedCount.value === 0 &&
          targets.value.length > 0 &&
          persisted.value?.targets.some((target) => target.catalogs.length > 0)))),
);
const savedRelationships = computed(() =>
  (persisted.value?.results ?? []).flatMap((row) => {
    const catalog = row.saved_catalog_asset_id ?? row.catalog_asset_id;
    return catalog ? [{ row, catalog }] : [];
  }),
);
const pendingRemovals = computed(() => {
  const catalogs = new Set(targets.value.flatMap((target) => target.catalogs.map((row) => row.id)));
  return savedRelationships.value.filter(
    ({ row, catalog }) => !datasourceIds.value.includes(row.id) || !catalogs.has(catalog),
  );
});
const removalWarning =
  'When you save, Marketplace will permanently remove the imported Soda checks and results for the removed mapping. Assets, Data Issues, and other mappings will be kept.';
const statusNames = {
  mapped: 'Mapped',
  not_mapped: 'Not mapped',
  not_validated: 'Not validated',
  ambiguous: 'Ambiguous',
  excluded: 'Excluded',
} as const;

function message(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback;
}
function acceptMapping(value: SodaCatalogMappingRead) {
  targets.value = value.targets;
  datasourceIds.value = value.datasource_ids;
  persisted.value = value;
  validated.value = !!value.results.length;
  guard.markSaved();
}
async function load() {
  loading.value = true;
  loadError.value = '';
  try {
    const [configuration, choices] = await Promise.all([
      getSodaCatalogMapping(id.value),
      getSodaUnityTargets(),
    ]);
    connections.value = choices;
    acceptMapping(configuration);
  } catch (error) {
    loadError.value = message(error, 'Unable to load catalog mapping. Retry to continue.');
  } finally {
    loading.value = false;
  }
}
onMounted(load);
watch(
  [targets, datasourceIds],
  () => {
    preview.value = undefined;
    mappingError.value = '';
    saved.value = false;
  },
  { flush: 'sync' },
);

function addTarget(targetId: number | null) {
  const target = targetId === null ? undefined : registered.value.get(targetId);
  if (!target || targets.value.some((item) => item.source_system_id === target.id)) return;
  targets.value = [
    ...targets.value,
    { source_system_id: target.id, name: target.name, catalogs: [] },
  ];
  adding.value = false;
}
async function removeTarget(target: SodaCatalogSelection) {
  const mapped = target.catalogs.some((catalog) => hasSelectedMapping(catalog.id));
  if (
    target.catalogs.length &&
    !(await confirmAction(
      `This removes ${target.catalogs.length} catalog selection(s) from ${target.name} when you save.${mapped ? ` ${removalWarning}` : ''}`,
      'Remove connection',
    ))
  )
    return;
  targets.value = targets.value.filter((item) => item.source_system_id !== target.source_system_id);
}
function showPicker(target: SodaCatalogSelection, event: MouseEvent) {
  pickerOpener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
  picker.value = target;
}
function closePicker() {
  picker.value = undefined;
  void nextTick(() => pickerOpener?.focus());
}
function applyPicker(catalogs: SodaCatalogChoice[]) {
  const targetId = picker.value?.source_system_id;
  targets.value = targets.value.map((item) =>
    item.source_system_id === targetId ? { ...item, catalogs } : item,
  );
  closePicker();
}
function hasSelectedMapping(catalogId: number) {
  return savedRelationships.value.some(
    ({ row, catalog }) => catalog === catalogId && datasourceIds.value.includes(row.id),
  );
}
function confirmCatalogRemoval(catalog: SodaCatalogChoice) {
  return hasSelectedMapping(catalog.id)
    ? confirmAction(`Unselect ${catalog.name}? ${removalWarning}`, 'Unselect catalog')
    : Promise.resolve(true);
}
async function toggleDatasource(row: SodaDatasourceOption, event: Event) {
  if (!datasourceIds.value.includes(row.id)) {
    datasourceIds.value = [...datasourceIds.value, row.id];
    return;
  }
  if (savedRelationships.value.some((entry) => entry.row.id === row.id)) {
    // Keep the checkbox aligned with the draft until the user accepts the warning.
    if (event.currentTarget instanceof HTMLInputElement) event.currentTarget.checked = true;
    if (!(await confirmAction(`Unselect ${row.name}? ${removalWarning}`, 'Unselect datasource')))
      return;
  }
  datasourceIds.value = datasourceIds.value.filter((value) => value !== row.id);
}
async function loadDatasources() {
  sourcesLoading.value = true;
  sourceError.value = '';
  try {
    const { host, port, username, source_system_id } = props.connection;
    datasources.value = await getSodaDatasources({
      source_system_id,
      connection: { connector_type: 'soda', host, port, username },
    });
  } catch (error) {
    sourceError.value = message(
      error,
      'Unable to load Soda datasources. Check the saved credentials and try again.',
    );
  } finally {
    sourcesLoading.value = false;
  }
}
function draft(revision: string): SodaCatalogMappingDraft {
  return {
    revision,
    target_connections: targets.value.map((target) => ({
      source_system_id: target.source_system_id,
      selected_catalog_ids: target.catalogs.map((catalog) => catalog.id),
    })),
    datasource_ids: datasourceIds.value,
    selected_catalog_locators: Object.fromEntries(
      targets.value.flatMap((target) =>
        target.catalogs.flatMap((catalog) =>
          catalog.locator ? [[String(catalog.id), catalog.locator]] : [],
        ),
      ),
    ),
  };
}
async function testMapping() {
  if (!canValidateMapping.value || !persisted.value) return;
  testing.value = true;
  mappingError.value = '';
  try {
    preview.value = (
      await previewSodaCatalogMapping(id.value, draft(persisted.value.revision))
    ).datasources;
    validated.value = true;
  } catch (error) {
    preview.value = undefined;
    mappingError.value = message(error, 'Unable to test the catalog mapping. Try again.');
  } finally {
    testing.value = false;
  }
}
async function saveMapping() {
  if (!canSaveMapping.value || !persisted.value) return;
  saving.value = true;
  mappingError.value = '';
  removed.value = false;
  saved.value = false;
  try {
    acceptMapping(await saveSodaCatalogMapping(id.value, draft(persisted.value.revision)));
    preview.value = undefined;
    saved.value = true;
    emit('saved');
  } catch (error) {
    preview.value = undefined;
    mappingError.value = message(error, 'Unable to save the catalog mapping. Try again.');
  } finally {
    saving.value = false;
  }
}

async function breakMapping(row: SodaDatasourceOption) {
  const revision = persisted.value?.revision;
  const catalog = row.catalog_asset_id;
  if (!revision || !catalog || blocked.value || guard.dirty.value || preview.value) return;
  if (
    !(await confirmAction(
      `Break the mapping from ${row.name} to ${row.catalog_name ?? 'this catalog'}? Its imported Soda checks and results will be permanently removed from Marketplace. Assets, Data Issues, and other datasources will be kept. This cannot be undone.`,
      'Break mapping',
    ))
  )
    return;
  if (revision !== persisted.value?.revision || blocked.value || guard.dirty.value || preview.value)
    return;
  saving.value = true;
  saved.value = false;
  removed.value = false;
  mappingError.value = '';
  try {
    acceptMapping(
      await breakSodaCatalogMapping(id.value, row.id, { revision, catalog_asset_id: catalog }),
    );
    removed.value = true;
    emit('saved');
  } catch (error) {
    mappingError.value = message(error, 'Unable to break the Soda mapping. Try again.');
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section class="soda-mapping" aria-labelledby="soda-mapping-heading">
    <header>
      <h2 id="soda-mapping-heading">Catalog mapping</h2>
      <p class="glossary-form-message">
        Select Unity Catalog connections and configure catalog mappings for Soda.
      </p>
    </header>
    <p v-if="loading" role="status">Loading catalog mapping…</p>
    <div v-else-if="loadError" role="alert">
      <p>{{ loadError }}</p>
      <button class="secondary-button" type="button" @click="load">Retry</button>
    </div>
    <template v-else-if="persisted">
      <section class="glossary-edit-card soda-mapping__card" aria-labelledby="soda-mapping-targets">
        <div class="soda-mapping__header">
          <div>
            <h3 id="soda-mapping-targets">Target Unity Catalog connections</h3>
            <p class="glossary-form-message">
              Choose connections, then configure which catalogs are eligible for Soda mapping.
            </p>
          </div>
          <button
            class="secondary-button"
            type="button"
            :disabled="blocked || !available.length"
            :aria-expanded="adding"
            @click="adding = !adding"
          >
            <Plus :size="16" aria-hidden="true" /> Add connection
          </button>
        </div>
        <AppSelect
          v-if="adding"
          id="soda-add-connection"
          :model-value="null"
          label="Unity Catalog connection"
          placeholder="Search registered connections"
          :options="available"
          :disabled="blocked"
          searchable
          @update:model-value="addTarget"
        />
        <p v-if="!targets.length" class="glossary-form-message">
          {{
            connections.length
              ? 'No catalog mapping configured.'
              : 'No eligible Unity Catalog connections are registered.'
          }}
        </p>
        <MarketplaceTableSurface v-else label="Target Unity Catalog connections" compact>
          <thead>
            <tr>
              <th scope="col">Connection</th>
              <th scope="col">Available catalogs</th>
              <th scope="col">Selected catalogs</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="target in targets" :key="target.source_system_id">
              <th scope="row">
                <span class="soda-mapping__actions"
                  ><Database :size="16" aria-hidden="true" />{{ target.name }}</span
                >
              </th>
              <td>
                {{ registered.get(target.source_system_id)?.available_catalogs ?? 'Unavailable' }}
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="
                    target.catalogs.length ? `${target.catalogs.length} selected` : 'Not configured'
                  "
                  :tone="target.catalogs.length ? 'success' : 'neutral'"
                />
                <span v-if="target.catalogs.some((catalog) => catalog.available === false)">
                  · Needs repair</span
                >
              </td>
              <td>
                <div class="soda-mapping__actions">
                  <button
                    class="secondary-button"
                    type="button"
                    :disabled="blocked || !registered.has(target.source_system_id)"
                    @click="showPicker(target, $event)"
                  >
                    Configure catalogs
                  </button>
                  <button
                    class="secondary-button"
                    type="button"
                    :disabled="blocked"
                    @click="removeTarget(target)"
                  >
                    Remove
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <p class="glossary-form-message">
          {{ targets.length }} connections · {{ selectedCount }} catalogs selected
        </p>
        <p v-if="hasStale" class="glossary-form-message glossary-form-message--error" role="alert">
          Remove unavailable connections or repair stale selections in Configure catalogs before
          saving.
        </p>
      </section>
      <section class="glossary-edit-card soda-mapping__card" aria-labelledby="soda-mapping-sources">
        <div class="soda-mapping__header">
          <div>
            <h3 id="soda-mapping-sources">Soda datasources and validation</h3>
            <p class="glossary-form-message">
              Only selected catalogs are eligible. This validates catalog paths, not table, view, or
              column matches, and imports no quality results.
            </p>
          </div>
          <button
            class="secondary-button"
            type="button"
            :disabled="blocked || sourcesLoading || !connection.credentials_configured"
            @click="loadDatasources"
          >
            {{ sourcesLoading ? 'Loading datasources…' : 'Load Soda datasources' }}
          </button>
        </div>
        <p
          v-if="sourceError"
          class="glossary-form-message glossary-form-message--error"
          role="alert"
        >
          {{ sourceError }}
        </p>
        <template v-if="datasources || datasourceIds.length">
          <label v-if="datasources" for="soda-datasource-search">Search Soda datasources</label>
          <input
            v-if="datasources"
            id="soda-datasource-search"
            v-model="datasourceSearch"
            class="glossary-form-control"
            type="search"
          />
          <fieldset v-if="rows.length" class="soda-mapping__sources" :disabled="blocked">
            <legend>Soda datasources · {{ datasourceIds.length }} selected</legend>
            <label v-for="row in rows" :key="row.id">
              <input
                type="checkbox"
                :checked="datasourceIds.includes(row.id)"
                @change="toggleDatasource(row, $event)"
              />
              {{ row.label === row.name ? row.name : `${row.label} (${row.name})` }}
              <span v-if="datasources && !liveDatasourceIds.has(row.id)">
                · No longer returned by Soda</span
              >
            </label>
          </fieldset>
          <p v-else role="status">No Soda datasources found.</p>
        </template>
        <p v-if="outOfDate" role="status">
          Previous mapping validation is out of date. Test mapping or save to revalidate.
        </p>
        <p v-if="results.length" role="status">
          {{ mappedCount }} mapped · {{ results.length - mappedCount }} not included in scans
        </p>
        <SodaMappingActions
          v-if="results.length"
          v-slot="actions"
          :source-id="id"
          :sources="results"
          :enabled="connection.is_enabled && !preview && !guard.dirty.value && !blocked"
        >
          <MarketplaceTableSurface
            :label="preview ? 'Soda mapping preview' : 'Saved Soda mappings'"
            compact
          >
            <thead>
              <tr>
                <th scope="col">Soda datasource</th>
                <th scope="col">Target Unity Catalog connection</th>
                <th scope="col">Target catalog</th>
                <th scope="col">Status</th>
                <th v-if="actions.enabled" scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in results" :key="row.id">
                <td :title="row.id">{{ row.name }}</td>
                <td>{{ row.target_connection_name ?? '—' }}</td>
                <td>
                  <a v-if="row.catalog_asset_id" :href="`#assets/${row.catalog_asset_id}`">{{
                    row.catalog_name
                  }}</a
                  ><template v-else>—</template>
                </td>
                <td>
                  <MarketplaceStatusBadge
                    :label="statusNames[row.mapping_status ?? 'not_validated']"
                    :tone="row.mapping_status === 'mapped' ? 'success' : 'warning'"
                  />
                  <small v-if="row.mapping_reason" class="soda-mapping__reason">{{
                    row.mapping_reason
                  }}</small>
                </td>
                <td v-if="actions.enabled">
                  <div
                    v-if="row.mapping_status === 'mapped'"
                    class="soda-mapping__actions soda-mapping__row-actions"
                  >
                    <button
                      type="button"
                      class="secondary-button"
                      :aria-expanded="actions.previewId === row.id"
                      :aria-controls="
                        actions.previewId === row.id ? 'soda-import-preview-' + row.id : undefined
                      "
                      :disabled="actions.retiring"
                      @click="actions.togglePreview(row.id)"
                    >
                      {{ actions.previewId === row.id ? 'Close preview' : 'Preview import' }}
                    </button>
                    <button
                      type="button"
                      class="secondary-button"
                      :aria-expanded="actions.reconcileId === row.id"
                      :aria-controls="
                        actions.reconcileId === row.id ? 'soda-reconciliation-' + row.id : undefined
                      "
                      :disabled="actions.retiring"
                      @click="actions.toggleReconciliation(row.id)"
                    >
                      {{
                        actions.reconcileId === row.id ? 'Close reconciliation' : 'Reconcile checks'
                      }}
                    </button>
                    <button
                      type="button"
                      class="secondary-button"
                      :disabled="actions.retiring"
                      @click="breakMapping(row)"
                    >
                      Break mapping
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>
        </SodaMappingActions>
        <p
          v-if="mappingError"
          class="glossary-form-message glossary-form-message--error"
          role="alert"
        >
          {{ mappingError }}
        </p>
        <p v-if="removed" role="status">Soda mapping broken and imported evidence removed.</p>
        <p v-else-if="saved" role="status">Catalog mapping saved.</p>
        <p v-else-if="guard.dirty.value" class="glossary-form-message">
          Unsaved catalog mapping changes.
        </p>
        <p v-if="pendingRemovals.length" class="glossary-form-message" role="status">
          Saving will permanently remove imported Soda evidence for {{ pendingRemovals.length }}
          {{ pendingRemovals.length === 1 ? 'mapping' : 'mappings' }}.
        </p>
        <div class="soda-mapping__actions">
          <button
            class="secondary-button"
            type="button"
            :disabled="!canValidateMapping"
            @click="testMapping"
          >
            {{ testing ? 'Testing mapping…' : 'Test mapping' }}
          </button>
          <button
            class="primary-button"
            type="button"
            :disabled="!canSaveMapping"
            @click="saveMapping"
          >
            {{ saving ? 'Saving mapping…' : 'Save catalog mapping' }}
          </button>
        </div>
        <p
          v-if="
            (guard.dirty.value || selectedCount || datasourceIds.length) &&
            !canSaveMapping &&
            (!selectedCount || !datasourceIds.length) &&
            !blocked
          "
          class="glossary-form-message"
        >
          Select at least one catalog and one Soda datasource before saving.
        </p>
      </section>
      <SodaCatalogPicker
        v-if="picker"
        :key="picker.source_system_id"
        :target="picker"
        :reservations="reservations"
        :confirm-removal="confirmCatalogRemoval"
        @close="closePicker"
        @apply="applyPicker"
      />
    </template>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.soda-mapping,
.soda-mapping__card {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
}
.soda-mapping :is(h2, h3, p) {
  margin: 0;
  overflow-wrap: anywhere;
}
.soda-mapping__header,
.soda-mapping__actions,
.soda-mapping__sources label {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.soda-mapping__header {
  justify-content: space-between;
}
.soda-mapping__row-actions > .secondary-button {
  min-height: var(--space-6);
  padding-block: var(--space-1);
}
.soda-mapping__sources {
  display: grid;
  gap: var(--space-2);
  max-height: 16rem;
  margin: 0;
  padding: var(--space-2);
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.soda-mapping__reason {
  display: block;
}
</style>
