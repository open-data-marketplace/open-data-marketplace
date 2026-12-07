<script setup lang="ts">
import { computed } from 'vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { assetOriginLabels, type AssetDetail } from '../../services/assets';
import { safeExternalUrl, sourceTypeLabel } from '../../services/sourceSystems';

const props = defineProps<{ asset: AssetDetail }>();

const formatter = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
// The API returns naive UTC timestamps; treat them as UTC when no offset is present.
function formatDate(value: string | null): string | null {
  if (!value) return null;
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? null : formatter.format(date);
}

const rows = computed(() => {
  const { asset } = props;
  const url = safeExternalUrl(asset.external_url);
  const entries: Array<{ label: string; value: string; href?: string }> = [
    { label: 'Origin', value: assetOriginLabels[asset.origin] },
    ...(asset.source_system
      ? [
          { label: 'Source system', value: asset.source_system.name },
          { label: 'Source type', value: sourceTypeLabel(asset.source_system.source_type) },
          ...(asset.source_system.environment
            ? [{ label: 'Environment', value: asset.source_system.environment }]
            : []),
        ]
      : []),
    ...(asset.external_qualified_name
      ? [{ label: 'External qualified name', value: asset.external_qualified_name }]
      : []),
    ...(asset.external_id ? [{ label: 'External ID', value: asset.external_id }] : []),
    ...(url ? [{ label: 'External link', value: 'Open in source', href: url }] : []),
    ...[
      { label: 'First discovered', value: formatDate(asset.first_discovered_at) },
      { label: 'Last seen', value: formatDate(asset.last_seen_at) },
      { label: 'Metadata updated', value: formatDate(asset.metadata_updated_at) },
    ].filter((row): row is { label: string; value: string } => row.value !== null),
  ];
  return entries;
});
const isMissing = computed(() => props.asset.status === 'missing');
</script>

<template>
  <section class="asset-provenance" aria-labelledby="asset-provenance-title">
    <h2 id="asset-provenance-title">Source / Provenance</h2>
    <MarketplaceStatusBadge
      v-if="isMissing"
      label="Missing from source"
      tone="warning"
      with-indicator
    />
    <dl>
      <div v-for="row in rows" :key="row.label" class="asset-provenance__row">
        <dt>{{ row.label }}</dt>
        <dd>
          <a v-if="row.href" :href="row.href" target="_blank" rel="noopener noreferrer">{{
            row.value
          }}</a>
          <template v-else>{{ row.value }}</template>
        </dd>
      </div>
    </dl>
  </section>
</template>

<style scoped>
.asset-provenance {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.asset-provenance h2 {
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
}
.asset-provenance dl {
  display: grid;
  gap: var(--space-2);
  margin: 0;
}
.asset-provenance__row {
  display: grid;
  grid-template-columns: minmax(8rem, 12rem) minmax(0, 1fr);
  gap: var(--space-3);
  font-size: var(--font-size-small);
}
.asset-provenance dt {
  color: var(--fg-secondary);
}
.asset-provenance dd {
  margin: 0;
  color: var(--fg-primary);
  overflow-wrap: anywhere;
}
.asset-provenance a {
  color: var(--link-color);
}
@media (max-width: 720px) {
  .asset-provenance__row {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-1);
  }
}
</style>
