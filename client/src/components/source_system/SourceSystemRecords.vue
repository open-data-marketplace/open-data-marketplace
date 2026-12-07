<script setup lang="ts">
import SourceScanHistory from './SourceScanHistory.vue';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import { onBeforeUnmount, ref, watch } from 'vue';
import { RefreshCw, Search } from '@lucide/vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { listSourceRelationships } from '../../services/sourceSystems';
import type { SourceRelationshipRead } from '../../services/generated/source_relationship_read';
const props = defineProps<{
  systemId: number;
  kind: 'relationships' | 'history';
  refreshKey: number;
  liveRun?: SourceSystemSyncRunRead | null;
  scopeNotice?: string | null;
  datasetType?: 'table' | 'collection';
  fieldType?: 'column' | 'field';
  quality?: boolean;
}>();
const emit = defineEmits<{ asset: [id: number] }>();
const relationships = ref<SourceRelationshipRead[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(false);
const error = ref('');
const search = ref('');
let revision = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
// Relationship browsing keeps its existing paginated endpoint and Asset-navigation behavior.
async function load() {
  const current = ++revision;
  loading.value = true;
  error.value = '';
  try {
    if (props.kind === 'history') return;
    const result = await listSourceRelationships(props.systemId, search.value.trim(), offset.value);
    if (current !== revision) return;
    relationships.value = result.items;
    total.value = result.total;
  } catch {
    if (current === revision)
      error.value = `Unable to load ${props.kind === 'history' ? 'scan history' : 'relationships'}. Please retry.`;
  } finally {
    if (current === revision) loading.value = false;
  }
}
watch(search, () => {
  revision += 1;
  clearTimeout(timer);
  timer = setTimeout(() => {
    offset.value = 0;
    void load();
  }, 250);
});
watch(
  () => props.refreshKey,
  () => void load(),
);
void load();
onBeforeUnmount(() => {
  revision += 1;
  clearTimeout(timer);
});
function page(value: number) {
  offset.value = (value - 1) * 8;
  void load();
}
</script>

<template>
  <SourceScanHistory
    :quality="quality"
    v-if="kind === 'history'"
    :system-id="systemId"
    :refresh-key="refreshKey"
    :scope-notice="scopeNotice"
    :live-run="liveRun"
    :dataset-type="datasetType"
    :field-type="fieldType"
  />
  <section v-else class="source-card" :aria-busy="loading">
    <header class="source-card-heading">
      <h2>Relationships</h2>
      <button type="button" class="source-icon-button" aria-label="Refresh records" @click="load">
        <RefreshCw :size="17" />
      </button>
    </header>
    <p v-if="scopeNotice" role="note">{{ scopeNotice }}</p>
    <label v-if="kind === 'relationships'" class="source-search"
      ><Search :size="17" /><input
        v-model="search"
        type="search"
        aria-label="Search relationships"
        placeholder="Search relationships..."
    /></label>
    <p v-if="error" role="alert" class="source-error">
      {{ error }} <button type="button" class="source-text-button" @click="load">Retry</button>
    </p>
    <MarketplaceTableSurface label="Source relationships" compact>
      <thead>
        <tr>
          <th scope="col">From</th>
          <th scope="col">Relationship</th>
          <th scope="col">To</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="edge in relationships" :key="edge.id">
          <td>
            <button
              type="button"
              class="source-text-button"
              @click="emit('asset', edge.source_asset_id)"
            >
              {{ edge.source_name }}
            </button>
          </td>
          <td>{{ edge.relationship_type_name }}</td>
          <td>
            <button
              type="button"
              class="source-text-button"
              @click="emit('asset', edge.target_asset_id)"
            >
              {{ edge.target_name }}
            </button>
          </td>
        </tr>
        <tr v-if="!relationships.length">
          <td colspan="3" class="source-empty">
            {{ loading ? 'Loading relationships...' : 'No matching persisted relationships.' }}
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <TechnicalMetadataPagination
      :offset="offset"
      :count="relationships.length"
      :total="total"
      :page-size="8"
      singular="relationship"
      plural="relationships"
      :loading="loading"
      @page="page"
    />
  </section>
</template>
