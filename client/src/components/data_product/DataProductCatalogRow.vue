<script setup lang="ts">
import { computed } from 'vue';
import { AlertTriangle, Code2, ExternalLink, ShieldCheck } from '@lucide/vue';
import ProductCompatibilityBadge from './ProductCompatibilityBadge.vue';
import './productCompatibility.css';
import type { DataProductDiscoveryItem } from '../../services/dataProducts';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import UserLink from '../shared/UserLink.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import PublicationMethodBadge from './PublicationMethodBadge.vue';
import { DATA_PRODUCT_STATUSES } from './dataProductStatuses';

const props = defineProps<{
  product: DataProductDiscoveryItem;
  columns: string[];
  contractLoading: boolean;
  contractError?: string;
  deleting: boolean;
}>();
defineEmits<{ edit: []; delete: []; yaml: []; major: [] }>();
// Scores and outcomes come from the quality service; the row only formats their presentation.
const quality = computed(() => props.product.data_quality);
// Compatibility is additional to publication status and the independent Data Quality score.
const isBroken = computed(() => props.product.compatibility_status === 'broken');
const score = computed(() =>
  quality.value?.score == null
    ? 'Not assessed'
    : `${Number(quality.value.score).toLocaleString(undefined, { maximumFractionDigits: 2 })}%`,
);
const qualityLabel = computed(
  () =>
    ({ green: 'Healthy', amber: 'Needs attention', red: 'Critical', unknown: 'Not assessed' })[
      quality.value?.rag_status ?? 'unknown'
    ],
);
const qualityTone = computed(
  () =>
    ({ green: 'success', amber: 'warning', red: 'danger', unknown: 'neutral' })[
      quality.value?.rag_status ?? 'unknown'
    ] as 'success' | 'warning' | 'danger' | 'neutral',
);
const hasPublished = computed(() => !!props.product.current_published_version);
const publicationHistory = computed(
  () =>
    hasPublished.value ||
    props.product.status === 'published' ||
    !!props.product.current_release_id,
);
const contractLabel = computed(() =>
  !publicationHistory.value
    ? 'Not published'
    : props.product.declaration_available === false
      ? 'Unavailable'
      : 'YAML',
);
const contractExplanation = computed(() =>
  !publicationHistory.value
    ? 'Publishing creates the formal ODPS declaration.'
    : !props.product.can_view_declaration
      ? 'Sign in with access to view the stored ODPS declaration.'
      : props.product.declaration_available === false
        ? 'The stored declaration is unavailable. Open the viewer for details.'
        : 'Opens the current published ODPS declaration.',
);
</script>

<template>
  <tr :data-product-id="product.id" :class="{ 'product-compatibility-row': isBroken }">
    <td>
      <div class="catalog-product">
        <EntityIconBadge entity-type="data_product" size="small" />
        <div class="catalog-product-body">
          <div class="catalog-product-title">
            <a class="data-product-detail-link" :href="`#products/${product.id}`">{{
              product.name
            }}</a
            ><AlertTriangle
              v-if="isBroken"
              class="product-compatibility-mark"
              aria-hidden="true"
            /><span v-if="hasPublished" class="catalog-version"
              >v{{ product.current_published_version }}</span
            >
          </div>
          <div class="catalog-description data-product-definition">
            <DescriptionPreview :text="product.definition" />
          </div>
          <div class="catalog-meta">
            <span v-if="hasPublished">Major v{{ product.major_version }}</span
            ><span v-else-if="publicationHistory">Published version unavailable</span
            ><span v-else-if="product.proposed_version"
              >Proposed v{{ product.proposed_version }}</span
            ><span v-else>Not yet published</span
            ><a
              v-if="product.predecessor"
              :href="`#products/${product.predecessor.id}`"
              :aria-label="`Predecessor major v${product.predecessor.major_version}: ${product.predecessor.name}`"
              >Predecessor v{{ product.predecessor.major_version }}
              <ExternalLink aria-hidden="true" /></a
            ><span v-if="product.asset_count !== undefined"
              >{{ product.asset_count }}
              {{ publicationHistory ? 'assets' : 'selected assets' }}</span
            >
            <span v-if="isBroken" class="product-compatibility-remark">Schema issues detected</span>
          </div>
        </div>
      </div>
    </td>
    <td
      v-for="column in columns"
      :key="column"
      :class="[`catalog-cell-${column}`, { 'data-product-owner-cell': column === 'domain' }]"
    >
      <template v-if="column === 'domain'"
        ><div class="catalog-domain">{{ product.domain_name || 'Enterprise / shared' }}</div>
        <UserLink
          :user-id="product.data_product_owner_id"
          :display-name="product.owner_name || 'Unassigned'"
          show-avatar
      /></template>
      <template v-else-if="column === 'publication'"
        ><PublicationMethodBadge
          :method="product.publication_method"
          :known="product.creation_method_known === true"
        />
        <div v-if="product.creation_method_known" class="catalog-secondary">
          {{
            product.publication_method === 'steward_ui' ? 'Created via UI' : 'Created via API / MCP'
          }}
        </div></template
      >
      <template v-else-if="column === 'status'"
        ><div class="catalog-assurance">
          <MarketplaceStatusBadge
            :label="DATA_PRODUCT_STATUSES[product.status].label"
            :tone="
              product.status === 'published'
                ? 'success'
                : product.status === 'contained'
                  ? 'warning'
                  : 'neutral'
            "
            with-indicator
          />
          <ProductCompatibilityBadge v-if="isBroken" />
          <div class="catalog-assurance-secondary">
            <span v-if="product.certification_status" class="catalog-certified"
              ><ShieldCheck aria-hidden="true" />Certified</span
            ><ClassificationBadge
              v-if="product.classification_code"
              :code="product.classification_code"
              :target="{ target_type: 'DATA_PRODUCT', target_id: product.id }"
            /><span v-else class="catalog-secondary">Classification unavailable</span>
          </div>
        </div></template
      >
      <template v-else-if="column === 'quality'"
        ><a
          class="catalog-quality"
          :href="`#products/${product.id}`"
          :aria-label="`Data Quality for ${product.name}: ${score}, ${qualityLabel}`"
          :title="qualityLabel"
          ><MarketplaceStatusBadge :label="score" :tone="qualityTone" /><progress
            v-if="quality?.score != null"
            :value="Number(quality.score)"
            max="100"
            :aria-label="`Quality score for ${product.name}`"
            :class="`is-${quality.rag_status}`"
        /></a>
        <div v-if="quality && quality.total_assets > 0" class="catalog-secondary">
          {{ quality.assessed_assets }} / {{ quality.total_assets }} assets assessed
        </div>
        <div v-else class="catalog-secondary">
          {{ quality ? 'No eligible assets' : 'Quality unavailable' }}
        </div></template
      >
      <template v-else-if="column === 'contract'"
        ><span
          class="catalog-contract-explanation"
          :title="contractExplanation"
          :tabindex="!product.can_view_declaration ? 0 : undefined"
          :aria-describedby="`contract-help-${product.id}`"
          ><button
            type="button"
            class="catalog-contract"
            :disabled="!product.can_view_declaration || contractLoading"
            :aria-label="`${contractLabel} ODPS declaration for ${product.name}`"
            :aria-describedby="`contract-help-${product.id}`"
            @click="$emit('yaml')"
          >
            <Code2 aria-hidden="true" />{{ contractLoading ? 'Loading…' : contractLabel }}</button
          ><span :id="`contract-help-${product.id}`" class="sr-only">{{
            contractExplanation
          }}</span></span
        >
        <div v-if="contractError" class="catalog-contract-error" role="alert">
          {{ contractError
          }}<button
            type="button"
            :aria-label="`Retry declaration for ${product.name}`"
            @click="$emit('yaml')"
          >
            Retry
          </button>
        </div></template
      >
      <template v-else-if="column === 'type'">{{ product.type }}</template
      ><template v-else-if="column === 'frequency'">{{ product.update_frequency }}</template>
    </td>
    <td class="catalog-cell-actions">
      <MarketplaceActionsMenu
        v-if="product.can_edit || product.can_delete || product.can_create_major"
        :label="`Actions for ${product.name}`"
        compact
        ><button
          v-if="product.can_edit"
          class="action-item"
          role="menuitem"
          type="button"
          @click="$emit('edit')"
        >
          Edit data product</button
        ><button
          v-if="product.can_create_major"
          class="action-item"
          role="menuitem"
          type="button"
          @click="$emit('major')"
        >
          Create new major version</button
        ><button
          v-if="product.can_delete"
          class="action-item"
          role="menuitem"
          type="button"
          :disabled="deleting"
          @click="$emit('delete')"
        >
          {{ deleting ? 'Deleting…' : 'Delete data product' }}
        </button></MarketplaceActionsMenu
      ><span v-else class="sr-only">No available actions</span>
    </td>
  </tr>
</template>

<style scoped>
/* Each major keeps its own metadata, contract and actions, even inside a family. */
td {
  font-size: var(--font-size-caption);
  vertical-align: top;
}
.catalog-product {
  display: flex;
  align-items: start;
  gap: var(--space-3);
}
.catalog-product-body {
  min-width: 0;
}
.catalog-product-title {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.catalog-product-title > a {
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.catalog-product-title > a:hover {
  text-decoration: underline;
}
.catalog-version {
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-badge);
  white-space: nowrap;
}
/* Keep the existing keyboard-readable full definition behind the compact two-line preview. */
.catalog-description {
  margin-block: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.catalog-description :deep(.description-preview__excerpt),
.catalog-description > :deep(.description-preview__full) {
  margin: 0;
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.catalog-description :deep(.description-preview__action) {
  margin-top: 0;
  font-size: var(--font-size-badge);
}
.catalog-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.catalog-meta > * + *::before {
  margin-right: var(--space-1);
  content: '·';
}
.catalog-meta a {
  color: inherit;
  text-decoration: none;
}
.catalog-meta a:hover {
  text-decoration: underline;
}
.catalog-meta svg {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
  vertical-align: middle;
}
.catalog-cell-domain :deep(.owner-avatar--small) {
  width: var(--space-5);
  height: var(--space-5);
  font-size: var(--font-size-badge);
}
.catalog-domain {
  margin-bottom: var(--space-2);
}
.catalog-secondary {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.catalog-assurance {
  display: flex;
  flex-direction: column;
  align-items: start;
  gap: var(--space-1);
}
.catalog-assurance-secondary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
}
.catalog-certified {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.catalog-certified svg {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
}
.catalog-quality {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  text-decoration: none;
}
.catalog-quality progress {
  width: var(--space-9);
  min-width: 0;
  flex: 1 1 var(--space-9);
  height: var(--space-1);
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-muted);
}
.catalog-quality progress::-webkit-progress-bar {
  background: var(--border-subtle);
}
.catalog-quality progress::-webkit-progress-value {
  background: currentColor;
}
.catalog-quality progress::-moz-progress-bar {
  background: currentColor;
}
.catalog-quality .is-green {
  color: var(--status-success);
}
.catalog-quality .is-amber {
  color: var(--status-warning);
}
.catalog-quality .is-red {
  color: var(--status-danger);
}
td.catalog-cell-contract {
  padding-inline: var(--space-3);
  text-align: right;
}
.catalog-contract {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  min-height: var(--space-7);
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--fg-muted);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-badge);
  white-space: nowrap;
  cursor: pointer;
}
.catalog-contract svg {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
}
.catalog-contract:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.catalog-contract:disabled {
  border-color: var(--border-default);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.catalog-contract-error {
  color: var(--status-danger);
  font-size: var(--font-size-badge);
}
.catalog-cell-actions {
  text-align: center;
}
</style>
