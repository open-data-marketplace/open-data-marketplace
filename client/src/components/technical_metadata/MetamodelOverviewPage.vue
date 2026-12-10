<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { ArrowRight, Network, Search, Table2 } from '@lucide/vue';
import { assetTypeIcon } from '../shared/assetTypeIcons';
import AppSelect from '../shared/AppSelect.vue';
import TechnicalAssetTypeIcon from '../shared/TechnicalAssetTypeIcon.vue';
import { listAllAssetTypes, type AssetType } from '../../services/assetTypes';
import {
  listAllAssetRelationshipTypes,
  type AssetRelationshipType,
} from '../../services/assetRelationshipTypes';
import { attributeDataTypeLabel } from '../../services/assetAttributeTypes';
import { listAssetAttributeTypes } from '../../services/assets';
import type { AssetAttributeTypeRead } from '../../services/generated/asset_attribute_type_read';
import MetamodelGraph from './MetamodelGraph.vue';

const assetTypes = ref<AssetType[]>([]);
const relationshipTypes = ref<AssetRelationshipType[]>([]);
// Each view owns its filters so opening the Table leaves the graph context intact.
const view = defineModel<'graph' | 'table'>('view', { default: 'graph' });
const graphFilters = reactive({
  asset: null as number | null,
  relationship: null as number | null,
});
const tableFilters = reactive({
  asset: null as number | null,
  relationship: null as number | null,
});
const filters = computed(() => (view.value === 'table' ? tableFilters : graphFilters));
const selectedId = computed({
  get: () => filters.value.asset,
  set: (id) => {
    filters.value.asset = id;
  },
});
const relationshipId = computed({
  get: () => filters.value.relationship,
  set: (id) => {
    filters.value.relationship = id;
  },
});

// Reset the Table when entering it, while leaving its filters usable after opening.
watch(
  view,
  (mode) => {
    if (mode === 'table') {
      tableFilters.asset = null;
      tableFilters.relationship = null;
    }
  },
  { flush: 'sync' },
);
const loading = ref(true);
const error = ref(false);
const attributes = ref<AssetAttributeTypeRead[]>([]);
const attributeState = ref<'loading' | 'error' | 'ready'>('ready');
const retryAttributes = ref(0);

// Load definitions together so every connection can resolve both endpoints.
async function load() {
  loading.value = true;
  error.value = false;
  try {
    const [assets, relationships] = await Promise.all([
      listAllAssetTypes(),
      listAllAssetRelationshipTypes(),
    ]);
    assetTypes.value = assets;
    relationshipTypes.value = relationships;
    graphFilters.asset =
      (
        assets.find((type) => type.code === 'column' && type.is_active) ??
        assets.find((type) => type.is_active) ??
        assets[0]
      )?.id ?? null;
    graphFilters.relationship =
      relationships.find((type) => type.code === 'contains' && type.is_active)?.id ?? null;
  } catch {
    error.value = true;
  } finally {
    loading.value = false;
  }
}
onMounted(load);

// Ignore outdated responses when someone quickly moves between Asset Types.
watch([selectedId, retryAttributes], async ([id], _previous, onCleanup) => {
  attributes.value = [];
  if (id === null) return;
  let current = true;
  onCleanup(() => {
    current = false;
  });
  attributeState.value = 'loading';
  try {
    const page = await listAssetAttributeTypes(id, true);
    if (!current) return;
    attributes.value = page.items;
    attributeState.value = 'ready';
  } catch {
    if (current) attributeState.value = 'error';
  }
});

const byId = computed(() => new Map(assetTypes.value.map((type) => [type.id, type])));
const selected = computed(() =>
  selectedId.value === null ? undefined : byId.value.get(selectedId.value),
);
const assetOptions = computed(() => [
  { value: null, label: 'All asset types', icon: Search },
  ...assetTypes.value.map((type) => ({
    value: type.id,
    label: type.name,
    icon: Search,
    description: type.code,
    badge: type.is_active ? undefined : 'Inactive',
  })),
]);
const relationshipOptions = computed(() => [
  { value: null, label: 'All relationship types' },
  ...relationshipTypes.value.map((type) => ({
    value: type.id,
    label: `Relationship type: ${type.name}`,
    badge: type.is_active ? undefined : 'Inactive',
  })),
]);

// Keep unrestricted definitions separate from explicitly configured directional pairs.
const filteredRelationships = computed(() =>
  relationshipTypes.value.filter(
    (type) => relationshipId.value === null || type.id === relationshipId.value,
  ),
);
const unrestricted = computed(() =>
  filteredRelationships.value.filter((type) => !type.constraints.length),
);
const connections = computed(() =>
  filteredRelationships.value.flatMap((relationship) =>
    relationship.constraints.flatMap((pair) => {
      const source = byId.value.get(pair.source_asset_type_id);
      const target = byId.value.get(pair.target_asset_type_id);
      if (
        !source ||
        !target ||
        (selected.value && source.id !== selectedId.value && target.id !== selectedId.value)
      )
        return [];
      return [
        { key: `${relationship.id}-${source.id}-${target.id}`, source, target, relationship },
      ];
    }),
  ),
);
const directions = computed(() => [
  {
    label: 'Incoming',
    rows: connections.value.filter(({ target }) => target.id === selectedId.value),
  },
  {
    label: 'Outgoing',
    rows: connections.value.filter(({ source }) => source.id === selectedId.value),
  },
]);
</script>

<template>
  <section
    class="metadata-management metamodel"
    aria-labelledby="metamodel-title"
    :aria-busy="loading"
  >
    <header class="metadata-management__header">
      <div>
        <h2 id="metamodel-title">Metamodel Overview</h2>
        <p v-if="view === 'graph'">Explore allowed relationships between asset types.</p>
      </div>
    </header>
    <div v-if="loading" class="metadata-state" role="status">Loading metamodel…</div>
    <div v-else-if="error" class="metadata-state">
      <p role="alert">The metamodel could not be loaded.</p>
      <button class="secondary-button" type="button" @click="load">Retry</button>
    </div>
    <div v-else-if="!assetTypes.length" class="metadata-state marketplace-empty-row">
      <span class="marketplace-empty-message">No asset types defined.</span>
    </div>
    <div v-else class="metamodel__body">
      <div class="metamodel__controls">
        <AppSelect
          id="metamodel-asset-type"
          v-model="selectedId"
          label="Find an asset type"
          :options="assetOptions"
          searchable
          label-hidden
          search-placeholder="Search asset types…"
        />
        <AppSelect
          id="metamodel-relationship-type"
          v-model="relationshipId"
          label="Relationship type"
          :options="relationshipOptions"
          label-hidden
        />
        <div class="metamodel__switch" role="group" aria-label="Metamodel view">
          <button type="button" :aria-pressed="view === 'graph'" @click="view = 'graph'">
            <Network aria-hidden="true" /> Graph
          </button>
          <button type="button" :aria-pressed="view === 'table'" @click="view = 'table'">
            <Table2 aria-hidden="true" /> Table
          </button>
        </div>
      </div>
      <div v-if="unrestricted.length" class="metamodel__notice">
        <strong>Unrestricted by asset type</strong>
        <ul>
          <li v-for="type in unrestricted" :key="type.id">
            {{ type.name }}{{ type.is_active ? '' : ' (Inactive)' }}
          </li>
        </ul>
      </div>
      <div class="metamodel__workspace" :class="{ 'metamodel__workspace--full': !selected }">
        <div v-if="view === 'graph'" class="metamodel__pane">
          <MetamodelGraph
            v-if="selected"
            :selected="selected"
            :connections="connections"
            @select="selectedId = $event"
          />
          <p v-else class="metadata-state">
            Select an asset type to explore its direct connections.
          </p>
        </div>
        <div v-else class="metamodel__pane metamodel__table">
          <table v-if="connections.length">
            <caption class="sr-only">
              Allowed combinations
            </caption>
            <thead>
              <tr>
                <th scope="col">Source asset type</th>
                <th scope="col">Relationship type</th>
                <th scope="col">Target asset type</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="{ key, source, target, relationship } in connections" :key="key">
                <td>
                  <button
                    class="metamodel__link metamodel__endpoint"
                    type="button"
                    @click="selectedId = source.id"
                  >
                    <component :is="assetTypeIcon(source.code)" aria-hidden="true" />
                    <span>{{ source.name }}{{ source.is_active ? '' : ' (Inactive)' }}</span>
                  </button>
                </td>
                <td>
                  <span class="metamodel__relationship">
                    {{ relationship.name }}{{ relationship.is_active ? '' : ' (Inactive)' }}
                    <ArrowRight aria-hidden="true" />
                  </span>
                </td>
                <td>
                  <button
                    class="metamodel__link metamodel__endpoint"
                    type="button"
                    @click="selectedId = target.id"
                  >
                    <component :is="assetTypeIcon(target.code)" aria-hidden="true" />
                    <span>{{ target.name }}{{ target.is_active ? '' : ' (Inactive)' }}</span>
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="marketplace-empty-message marketplace-empty-row">
            No configured combinations match these filters.
          </p>
        </div>
        <aside
          v-if="selected"
          class="metamodel__pane metamodel__details"
          aria-labelledby="metamodel-selected"
        >
          <header class="metamodel__identity">
            <TechnicalAssetTypeIcon :type="selected.code" />
            <div>
              <h3 id="metamodel-selected">{{ selected.name }}</h3>
              <span>{{ selected.code }}</span>
            </div>
            <span
              class="metamodel__status"
              :class="{ 'metamodel__status--active': selected.is_active }"
              >{{ selected.is_active ? 'Active' : 'Inactive' }}</span
            >
          </header>
          <section
            v-for="{ label, rows } in directions.filter((group) => group.rows.length)"
            :key="label"
            class="metamodel__detail-section"
          >
            <h4>{{ label }}</h4>
            <ul>
              <li
                v-for="{ key, source, target, relationship } in rows"
                :key="key"
                class="metamodel__direction"
              >
                <button class="metamodel__link" type="button" @click="selectedId = source.id">
                  {{ source.name }}
                </button>
                <ArrowRight aria-label="to" />
                <button class="metamodel__link" type="button" @click="selectedId = target.id">
                  {{ target.name }}
                </button>
                <small v-if="relationshipId === null || !relationship.is_active"
                  >{{ relationship.name }}{{ relationship.is_active ? '' : ' (Inactive)' }}</small
                >
              </li>
            </ul>
          </section>
          <section class="metamodel__detail-section">
            <h4>Attribute Definitions</h4>
            <p v-if="attributeState === 'loading'" role="status">Loading attribute definitions…</p>
            <template v-else-if="attributeState === 'error'">
              <p role="alert">Attribute definitions could not be loaded.</p>
              <button class="secondary-button" type="button" @click="retryAttributes++">
                Retry attributes
              </button>
            </template>
            <dl v-else-if="attributes.length">
              <div v-for="attribute in attributes" :key="attribute.id">
                <dt>{{ attribute.name }}{{ attribute.is_active ? '' : ' (Inactive)' }}</dt>
                <dd>{{ attributeDataTypeLabel(attribute.data_type) }}</dd>
              </div>
            </dl>
            <p v-else>No attribute definitions for this asset type.</p>
          </section>
        </aside>
      </div>
    </div>
  </section>
</template>

<style scoped src="./technical-metadata-management.css"></style>
<style scoped>
/* Match the shared admin card, with independent space for the graph and its inspector. */
.metamodel .metadata-management__header h2 {
  font-size: var(--font-size-section-heading);
}
.metamodel__body {
  padding: 0 var(--space-5) var(--space-4);
}
.metamodel__controls {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr) auto;
  gap: var(--space-3);
  align-items: end;
  margin-bottom: var(--space-5);
}
.metamodel__switch {
  display: flex;
  justify-self: end;
  margin-inline-start: var(--space-8);
}
.metamodel__switch button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: var(--space-7);
  padding: 0 var(--space-4);
  border: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.metamodel__switch button:first-child {
  border-radius: var(--radius-md) 0 0 var(--radius-md);
}
.metamodel__switch button:last-child {
  border-radius: 0 var(--radius-md) var(--radius-md) 0;
}
.metamodel__switch button[aria-pressed='true'] {
  background: var(--status-success-bg);
  border-color: var(--status-success);
  font-weight: 600;
}
.metamodel__switch svg,
.metamodel__direction svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: 0 0 auto;
}
.metamodel__notice {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  margin-bottom: var(--space-4);
  color: var(--fg-secondary);
}
.metamodel__notice ul {
  margin-block: var(--space-1) 0;
}
.metamodel__workspace {
  display: grid;
  grid-template-columns: minmax(0, 2.15fr) minmax(0, 1fr);
  gap: var(--space-3);
}
.metamodel__workspace--full {
  grid-template-columns: minmax(0, 1fr);
}
.metamodel__pane {
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
/* Keep the relationship direction visible while fitting more pairs in the table. */
.metamodel__details {
  padding: var(--space-4);
}
.metamodel__table {
  overflow: auto;
  align-self: start;
}
.metamodel__table table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: var(--font-size-small);
}
.metamodel__table :is(th, td) {
  padding: var(--space-1) var(--space-5);
  text-align: start;
  border-bottom: var(--border-width) solid var(--border-subtle);
  overflow-wrap: anywhere;
}
.metamodel__table th {
  padding-block: var(--space-3);
  background: var(--bg-canvas);
  color: var(--fg-heading);
}
.metamodel__table tbody tr:nth-child(even) {
  background: color-mix(in srgb, var(--bg-canvas) 62%, var(--bg-surface));
}
.metamodel__table tbody tr:hover {
  background: var(--bg-hover);
}
.metamodel__table tbody tr:last-child td {
  border-bottom: 0;
}
.metamodel__table > p {
  margin: var(--space-4);
}
.metamodel__endpoint,
.metamodel__relationship {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.metamodel__table .metamodel__endpoint {
  min-height: var(--space-5);
}
.metamodel__endpoint svg,
.metamodel__relationship svg {
  flex: 0 0 auto;
  width: var(--space-4);
  height: var(--space-4);
}
.metamodel__endpoint svg {
  color: var(--fg-muted);
}
.metamodel__relationship {
  max-width: 100%;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--status-success-bg);
  color: var(--status-success);
  line-height: var(--line-height-heading);
}
.metamodel :is(h3, h4) {
  margin: 0;
  color: var(--fg-heading);
}
.metamodel__identity {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
.metamodel__identity h3 {
  font-size: var(--font-size-card-title);
}
.metamodel__identity span {
  color: var(--fg-secondary);
}
.metamodel__identity .metamodel__status {
  margin-inline-start: auto;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  font-size: var(--font-size-caption);
}
.metamodel__identity .metamodel__status--active {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.metamodel__detail-section {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.metamodel__detail-section h4 {
  margin-bottom: var(--space-2);
}
.metamodel__detail-section :is(ul, dl, dd) {
  padding: 0;
  margin: 0;
}
.metamodel__detail-section :is(li, dl > div) {
  border-bottom: var(--border-width) solid var(--border-subtle);
  padding-block: var(--space-2);
}
.metamodel__detail-section dl > div {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
.metamodel__detail-section dt {
  font-weight: 600;
}
.metamodel__direction {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  list-style: none;
}
.metamodel__direction small {
  color: var(--fg-secondary);
}
.metamodel__link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-heading);
  font: inherit;
  font-weight: 600;
  text-align: start;
  overflow-wrap: anywhere;
}
.metamodel__link:hover {
  text-decoration: underline;
}
.metamodel :is(.metamodel__link, .metamodel__switch button):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (width <= 760px) {
  .metamodel__workspace,
  .metamodel__controls {
    grid-template-columns: minmax(0, 1fr);
  }
  .metamodel__switch {
    justify-self: start;
    margin-inline-start: 0;
  }
  .metamodel__body {
    padding-inline: var(--space-3);
  }
  .metamodel__table :is(th, td) {
    padding-inline: var(--space-2);
  }
  .metamodel__endpoint,
  .metamodel__relationship {
    gap: var(--space-1);
  }
  .metamodel__relationship {
    padding-inline: var(--space-1);
  }
}
</style>
