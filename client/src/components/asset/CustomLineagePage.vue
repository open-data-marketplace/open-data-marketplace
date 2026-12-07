<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageComposition from '../shared/MarketplacePageComposition.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import { computed, onMounted, ref } from 'vue';
import type { Connection } from '@vue-flow/core';
import { getAsset, listAssetTypes } from '../../services/assets';
import {
  createManualLineage,
  lineageWriteAccess,
  selectableLineageAssets,
  validateManualLineage,
  type LineageValidation,
  type ManualLineageRequest,
} from '../../services/customLineage';
import type { AssetRead } from '../../services/generated/asset_read';
import type { AssetDetailRead } from '../../services/generated/asset_detail_read';
import type { AssetTypeRead } from '../../services/generated/asset_type_read';
import type { LineageDocument } from '../../services/generated/lineage_document';
import type { ManualRelation } from '../../services/generated/manual_relation';
import AssetTypeIcon from './AssetTypeIcon.vue';
import { Info } from '@lucide/vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import LineageUploadWizard from './LineageUploadWizard.vue';
import CustomLineagePreview from './CustomLineagePreview.vue';

const props = defineProps<{ assetId: number }>();
const emit = defineEmits<{ done: []; cancel: [] }>();
const tab = ref<'manual' | 'upload'>('manual');
const context = ref<AssetDetailRead | null>(null);
const allowed = ref(false);
const loading = ref(true);
const selected = ref<AssetRead[]>([]);
const types = ref<AssetTypeRead[]>([]);
const candidates = ref<AssetRead[]>([]);
const name = ref('Custom lineage');
const description = ref('');
const search = ref('');
const source = ref('');
const target = ref('');
const transformation = ref('');
const relations = ref<ManualRelation[]>([]);
const inspected = ref<number | null>(props.assetId);
const busy = ref(false);
const error = ref('');
const report = ref<LineageValidation | null>(null);
const selectedAsset = computed(() => selected.value.find((asset) => asset.id === inspected.value));
const payload = computed<ManualLineageRequest>(() => ({
  name: name.value,
  description: description.value,
  asset_ids: selected.value.map((asset) => asset.id),
  relations: relations.value,
}));
// Manual graph identities are local UI keys; the manual API uses server-generated ID contracts.
const graph = computed<LineageDocument>(() => ({
  version: '1.0',
  metadata: { name: name.value },
  assets: selected.value.map((asset) => ({
    uri: `marketplace-asset:${asset.id}`,
    type:
      types.value.find((type) => type.id === asset.asset_type_id)?.code ||
      context.value?.asset_type.code ||
      'table',
  })),
  relations: relations.value.map((relation) => ({
    from: `marketplace-asset:${relation.source_asset_id}`,
    to: `marketplace-asset:${relation.target_asset_id}`,
    type: 'data_flow',
    transformation: relation.transformation,
  })),
}));
const resolutions = computed(() =>
  selected.value.map((asset) => ({
    uri: `marketplace-asset:${asset.id}`,
    type:
      graph.value.assets.find((item) => item.uri === `marketplace-asset:${asset.id}`)?.type || '',
    status: 'Matched' as const,
    name: asset.display_name || asset.name,
    asset_id: asset.id,
  })),
);
function addAsset(asset: AssetRead) {
  // The starting asset and repeated search selections appear only once.
  if (!selected.value.some((item) => item.id === asset.id)) selected.value.push(asset);
  inspected.value = asset.id;
  report.value = null;
}
function connect(from: number, to: number) {
  // Relationships are directed; the server decides which pairs and self-links are supported.
  if (!from || !to) return;
  relations.value.push({
    source_asset_id: from,
    target_asset_id: to,
    transformation: transformation.value.trim()
      ? { type: 'manual', description: transformation.value.trim() }
      : null,
  });
  report.value = null;
}
function canvasConnect(connection: Connection) {
  // Drag connections and keyboard-accessible selectors feed the same pending relationship list.
  connect(Number(connection.source?.split(':')[1]), Number(connection.target?.split(':')[1]));
}
async function findAssets() {
  // Search is bounded and scoped on the server before choices are returned.
  try {
    candidates.value = (await selectableLineageAssets(search.value)).items;
  } catch {
    error.value = 'Assets could not be loaded. Try again.';
  }
}
async function save() {
  // Review issues before publishing, then rely on independent transactional validation.
  busy.value = true;
  error.value = '';
  try {
    report.value = await validateManualLineage(payload.value);
    if (report.value.valid) {
      await createManualLineage(payload.value);
      emit('done');
    }
  } catch {
    error.value = 'Lineage could not be created. Check your permissions and validate again.';
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  // Preserve the originating asset as context without adding it to uploaded documents.
  try {
    const [asset, access, assetTypes] = await Promise.all([
      getAsset(props.assetId),
      lineageWriteAccess(props.assetId),
      listAssetTypes(),
    ]);
    context.value = asset;
    allowed.value = access;
    types.value = assetTypes.items;
    if (access) {
      addAsset(asset);
      await findAssets();
    }
  } catch {
    error.value = 'The lineage builder could not be loaded.';
  } finally {
    loading.value = false;
  }
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'manual', label: 'Build manually' },
    { id: 'upload', label: 'Upload lineage' },
  ].map((item) => ({
    ...item,
    controlId: `custom-lineage-${item.id}-tab`,
    panelId: `custom-lineage-${item.id}-panel`,
    class: 'custom-lineage-tab',
  })),
);
</script>

<template>
  <div class="custom-lineage-page">
    <MarketplacePage
      hero-family="asset"
      background="image"
      title-id="custom-lineage-title"
      :breadcrumbs="[
        { label: 'Home', href: '#discover' },
        { label: 'Data assets', href: '#assets' },
        {
          label: context?.display_name || context?.name || 'Asset',
          href: `#assets/${assetId}?tab=lineage`,
        },
        { label: 'Create lineage' },
      ]"
      ><template #header
        ><MarketplacePageHeader
          hero-family="asset"
          embedded
          variant="banner"
          :title="tab === 'upload' ? 'Upload lineage' : 'Create lineage'"
          title-id="custom-lineage-title"
          :description="
            tab === 'upload'
              ? 'Import data flows using JSON asset paths.'
              : 'Map how data moves between source systems, datasets, transformations, and data products.'
          "
          :show-brand-statement="false"
          with-leading
        >
          <template #leading>
            <AssetTypeIcon
              size="xl"
              :code="context?.asset_type.code || 'asset'"
              class="entity-hero-icon"
            />
          </template> </MarketplacePageHeader
      ></template>
      <div class="custom-lineage-content">
        <!-- Keep the originating Asset visible without crowding the creation workflow's hero. -->
        <aside v-if="context" class="custom-lineage-context" aria-label="Starting asset">
          <Info :size="20" aria-hidden="true" />
          <p>
            Starting asset: <strong>{{ context.display_name || context.name }}</strong> ·
            {{ context.external_qualified_name || context.asset_type.name }}
          </p>
        </aside>
        <p v-if="loading" role="status">Loading lineage builder…</p>
        <p v-if="error" class="custom-lineage-warning" role="alert">{{ error }}</p>
        <p v-if="!loading && !allowed" role="alert">
          You do not have permission to create lineage for this asset.
        </p>
        <template v-if="allowed">
          <MarketplacePageNavigation
            scope="page"
            class="custom-lineage-tabs"
            aria-label="Lineage creation method"
            :items="pageNavigationItems"
            :active-id="tab"
            mode="tabs"
            @select="(id) => (tab = id as typeof tab)"
          />
          <div
            :id="`custom-lineage-${tab}-panel`"
            role="tabpanel"
            :aria-labelledby="`custom-lineage-${tab}-tab`"
          >
            <LineageUploadWizard
              v-if="tab === 'upload'"
              @imported="emit('done')"
              @cancel="emit('cancel')"
            />
            <MarketplacePageComposition
              as="section"
              pattern="workspace"
              v-else
              aria-label="Manual lineage builder"
            >
              <form class="custom-lineage-card custom-lineage-metadata" @submit.prevent="save">
                <label>Lineage name<input v-model="name" required maxlength="255" /></label
                ><label>Description<input v-model="description" maxlength="5000" /></label>
              </form>
              <MarketplaceDetailLayout sidebar="expanded" class="custom-lineage-manual-layout">
                <section class="custom-lineage-card">
                  <h2>Build your data flow</h2>
                  <p>
                    Drag between node handles, or use the connection controls. Pan and zoom to
                    explore.
                  </p>
                  <CustomLineagePreview
                    :document="graph"
                    :resolutions="resolutions"
                    editable
                    :context-uri="`marketplace-asset:${assetId}`"
                    @connect="canvasConnect"
                    @select="inspected = Number($event.split(':')[1])"
                  />
                  <form
                    class="custom-lineage-connections"
                    @submit.prevent="connect(Number(source), Number(target))"
                  >
                    <label
                      >Source<select v-model="source" aria-label="Source" required>
                        <option value="">Select source</option>
                        <option v-for="asset in selected" :key="asset.id" :value="asset.id">
                          {{ asset.display_name || asset.name }}
                        </option>
                      </select></label
                    ><label
                      >Target<select v-model="target" aria-label="Target" required>
                        <option value="">Select target</option>
                        <option v-for="asset in selected" :key="asset.id" :value="asset.id">
                          {{ asset.display_name || asset.name }}
                        </option>
                      </select></label
                    ><label
                      >Transformation<input
                        v-model="transformation"
                        placeholder="Describe how data changes"
                        maxlength="5000" /></label
                    ><button type="submit">Add relationship</button>
                  </form>
                  <ul>
                    <li v-for="(relation, index) in relations" :key="index">
                      {{ selected.find((asset) => asset.id === relation.source_asset_id)?.name }} →
                      {{ selected.find((asset) => asset.id === relation.target_asset_id)?.name }}
                      <span v-if="relation.transformation"
                        >· {{ relation.transformation.description }}</span
                      >
                      <button
                        type="button"
                        :aria-label="`Remove relationship ${index + 1}`"
                        @click="
                          relations.splice(index, 1);
                          report = null;
                        "
                      >
                        Remove
                      </button>
                    </li>
                  </ul>
                </section>
                <aside class="custom-lineage-card">
                  <h2>Assets & details</h2>
                  <form class="custom-lineage-search" @submit.prevent="findAssets">
                    <label>Search existing assets<input v-model="search" type="search" /></label
                    ><button type="submit">Search</button>
                  </form>
                  <ul class="custom-lineage-candidates">
                    <li v-for="asset in candidates" :key="asset.id">
                      <button type="button" @click="addAsset(asset)">
                        {{ selected.some((item) => item.id === asset.id) ? '✓' : '+' }}
                        {{ asset.display_name || asset.name }}</button
                      ><small>{{ asset.external_qualified_name || 'Technical asset' }}</small>
                    </li>
                  </ul>
                  <section v-if="selectedAsset">
                    <h3>{{ selectedAsset.display_name || selectedAsset.name }}</h3>
                    <p>{{ selectedAsset.description || 'No description recorded.' }}</p>
                    <p>{{ selectedAsset.external_qualified_name }}</p>
                    <p>
                      {{ selectedAsset.status
                      }}<span v-if="selectedAsset.id === assetId"> · Starting asset</span>
                    </p>
                    <button type="button" @click="inspected = null">Clear selection</button>
                  </section>
                </aside>
              </MarketplaceDetailLayout>
              <ul v-if="report" class="custom-lineage-issues">
                <li v-for="issue in report.issues" :key="issue.path + issue.code">
                  <strong>{{ issue.severity }} · {{ issue.code }}</strong> {{ issue.message }}
                </li>
              </ul>
              <footer class="custom-lineage-footer">
                <button type="button" :disabled="busy" @click="emit('cancel')">Cancel</button
                ><span v-if="busy" role="status">Creating lineage…</span
                ><MarketplacePrimaryAction
                  label="Create lineage"
                  :disabled="busy || !name.trim() || !relations.length"
                  @click="save"
                />
              </footer>
            </MarketplacePageComposition>
          </div>
        </template></div
    ></MarketplacePage>
  </div>
</template>

<style src="./custom-lineage.css"></style>
