<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import EntityIcon from '../shared/EntityIcon.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import type { EffectiveClassification } from '../../services/classifications';
import type { DataProductAsset } from '../../services/dataProductAssets';
import type { DataQualityProductAsset } from '../../services/dataQuality';
import { AlertTriangle } from '@lucide/vue';
import type { AssetCompatibilityIssue } from '../../services/dataProductCompatibility';
import ProductCompatibilityPopover from './ProductCompatibilityPopover.vue';
import './productCompatibility.css';

defineProps<{
  assets: DataProductAsset[];
  preview?: boolean;
  classifications?: Map<string, EffectiveClassification>;
  classificationsLoading?: boolean;
  qualityByAsset?: Map<number, DataQualityProductAsset>;
  qualityLoading?: boolean;
  qualityError?: string;
  compatibilityIssues?: Map<number, AssetCompatibilityIssue[]>;
  compatibilityVersion?: string;
}>();
defineEmits<{ quality: [asset: DataProductAsset] }>();

function formatDate(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value));
}

function formatQualityScore(value: string | null | undefined): string {
  if (value === null || value === undefined) return 'Not assessed';
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(value))}%`;
}
</script>

<template>
  <div class="data-assets-table-scroll">
    <table class="data-assets-table" :class="{ 'data-assets-table--preview': preview }">
      <caption class="sr-only">
        Data assets included in this data product
      </caption>
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Description</th>
          <th scope="col">Type</th>
          <th scope="col">Source system</th>
          <th scope="col">Classification</th>
          <th v-if="experienceEnabled('quality_remediation_enabled')" scope="col">Quality</th>
          <th scope="col">Last updated</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="link in assets"
          :key="link.id"
          :data-asset-id="link.asset.id"
          :class="{ 'product-compatibility-row': compatibilityIssues?.get(link.asset.id)?.length }"
        >
          <td>
            <div class="data-assets-table__identity">
              <span class="data-assets-table__icon">
                <EntityIcon entity-type="data_asset" :asset-type="link.asset_type_name" size="sm" />
              </span>
              <span class="data-assets-table__name">
                <span class="data-assets-table__title"
                  ><a :href="`#assets/${link.asset.id}`"
                    ><strong>{{ link.asset.display_name || link.asset.name }}</strong></a
                  >
                  <AlertTriangle
                    v-if="compatibilityIssues?.get(link.asset.id)?.length"
                    class="product-compatibility-mark"
                    aria-hidden="true"
                /></span>
                <span v-if="link.asset.display_name" class="data-assets-table__technical-name">{{
                  link.asset.name
                }}</span>
                <span v-if="link.sibling_data_products?.length" class="data-assets-table__shared"
                  ><a
                    v-for="sibling in link.sibling_data_products"
                    :key="sibling.id"
                    :href="`#products/${sibling.id}`"
                    :title="sibling.name"
                    >Shared with v{{ sibling.major_version }}</a
                  ></span
                >
              </span>
            </div>
          </td>
          <td class="data-assets-table__description">
            {{ link.asset.description || '—' }}
            <div
              v-if="compatibilityIssues?.get(link.asset.id)?.length && compatibilityVersion"
              class="data-assets-table__compatibility"
            >
              <span class="product-compatibility-remark"
                >{{ compatibilityIssues.get(link.asset.id)![0]!.summary
                }}<span v-if="compatibilityIssues.get(link.asset.id)!.length > 1">
                  · {{ compatibilityIssues.get(link.asset.id)!.length - 1 }} more</span
                ></span
              >
              <ProductCompatibilityPopover
                :asset-name="link.asset.name"
                :version="compatibilityVersion"
                :issues="compatibilityIssues.get(link.asset.id)!"
              />
            </div>
          </td>
          <td>{{ link.asset_type_name }}</td>
          <td>{{ link.source_system_name || 'Manual asset' }}</td>
          <td>
            <ClassificationBadge
              :result="classifications?.get(`DATA_ASSET:${link.asset.id}`)"
              linked
              v-if="classifications?.get(`DATA_ASSET:${link.asset.id}`)"
              :code="
                classifications.get(`DATA_ASSET:${link.asset.id}`)!.effective_classification.code
              "
            /><span v-else>{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span>
          </td>
          <td v-if="experienceEnabled('quality_remediation_enabled')">
            <button
              type="button"
              @click="$emit('quality', link)"
              class="data-assets-table__quality"
              :class="`data-assets-table__quality--${qualityByAsset?.get(link.asset.id)?.rag_status ?? 'unknown'}`"
              :aria-busy="qualityLoading"
              :aria-label="
                qualityLoading
                  ? `Data Quality loading for ${link.asset.display_name || link.asset.name}`
                  : qualityError
                    ? `Data Quality unavailable for ${link.asset.display_name || link.asset.name}`
                    : `${formatQualityScore(qualityByAsset?.get(link.asset.id)?.score)} — View Data Quality for ${link.asset.display_name || link.asset.name}`
              "
            >
              <span class="data-assets-table__quality-dot" aria-hidden="true" />
              {{
                qualityLoading
                  ? 'Loading…'
                  : qualityError
                    ? 'Unavailable'
                    : formatQualityScore(qualityByAsset?.get(link.asset.id)?.score)
              }}
            </button>
          </td>
          <td>{{ formatDate(link.asset.updated_at) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.data-assets-table-scroll {
  overflow-x: auto;
  margin-top: var(--space-3);
}
.data-assets-table {
  width: 100%;
  min-width: 760px;
  border-collapse: separate;
  border-spacing: 0;
  text-align: left;
}
/* The overview preview prioritizes asset identity; the full inventory retains its natural widths. */
.data-assets-table--preview {
  table-layout: fixed;
}
.data-assets-table--preview th,
.data-assets-table--preview td {
  overflow-wrap: anywhere;
  white-space: normal;
}
.data-assets-table--preview th:first-child {
  width: 25%;
}
.data-assets-table--preview th:nth-child(2) {
  width: 20%;
}
.data-assets-table--preview .data-assets-table__description {
  min-width: 0;
}
.data-assets-table--preview .data-assets-table__quality {
  white-space: normal;
}
.data-assets-table th {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: 600;
  white-space: nowrap;
}
.data-assets-table th:first-child {
  border-top-left-radius: var(--radius-sm);
}
.data-assets-table th:last-child {
  border-top-right-radius: var(--radius-sm);
}
.data-assets-table td {
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  vertical-align: middle;
}
.data-assets-table tbody tr:last-child td {
  border-bottom: 0;
}
.data-assets-table tbody tr:hover {
  background: var(--bg-hover);
}
.data-assets-table__identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.data-assets-table__title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.data-assets-table__icon {
  display: inline-grid;
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  place-items: center;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.data-assets-table__icon :deep(svg) {
  width: 18px;
  height: 18px;
}
.data-assets-table__name {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.data-assets-table__name strong {
  color: var(--fg-primary);
  font-weight: 600;
}
.data-assets-table__name a {
  color: var(--link-color);
  text-decoration: none;
}
.data-assets-table__name a:hover {
  text-decoration: underline;
}
.data-assets-table__shared {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.data-assets-table__shared a {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-badge);
}
.data-assets-table__technical-name {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.data-assets-table__description {
  min-width: 10rem;
}
.data-assets-table__compatibility {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  margin-top: var(--space-1);
}
.data-assets-table__quality {
  display: inline-flex;
  min-height: 28px;
  align-items: center;
  gap: var(--space-1);
  padding: 0 var(--space-2);
  border: 0;
  border-radius: var(--radius-pill);
  appearance: none;
  line-height: 1.2;
  font-family: inherit;
  font-size: var(--font-size-badge);
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
}
.data-assets-table__quality:hover {
  text-decoration: underline;
}
.data-assets-table__quality:disabled {
  cursor: wait;
}
.data-assets-table__quality--green {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.data-assets-table__quality--amber {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.data-assets-table__quality--red {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.data-assets-table__quality--unknown {
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
}
.data-assets-table__quality-dot {
  width: 7px;
  height: 7px;
  flex: 0 0 7px;
  border-radius: 50%;
  background: currentColor;
}
</style>
