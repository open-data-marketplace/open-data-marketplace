<script setup lang="ts">
import { computed, ref } from 'vue';
import { Ban, Check, Folder, Search } from '@lucide/vue';
import type { BundleBinding } from '../../services/generated/bundle_binding';
import type { BundleDecision } from '../../services/generated/bundle_decision';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{
  bundles: BundleBinding[];
  decisions: BundleDecision[];
  requesterDecisions?: BundleDecision[];
  editable: boolean;
  busy?: boolean;
}>();
const emit = defineEmits<{ decision: [assetId: number, action: BundleDecision['action']] }>();
const search = ref('');
const filter = ref<'all' | 'include' | 'exclude'>('all');
const action = (id: number) =>
  props.decisions.find((entry) => entry.bundle_asset_id === id)?.action;
const requested = (id: number) =>
  props.requesterDecisions?.find((entry) => entry.bundle_asset_id === id)?.action;
const visible = computed(() => {
  // Search published metadata only. Hiding a root never changes its meaning or its decision.
  const query = search.value.trim().toLowerCase();
  return props.bundles.filter(
    (bundle) =>
      (filter.value === 'all' || action(bundle.bundle_asset_id) === filter.value) &&
      [bundle.logical_name, bundle.qualified_name, bundle.description].some((text) =>
        text?.toLowerCase().includes(query),
      ),
  );
});
const included = computed(
  () => props.bundles.filter((bundle) => action(bundle.bundle_asset_id) === 'include').length,
);

// Present the catalogue, schema, volume and relative bundle path alongside the exact source URI.
function physicalName(uri: string) {
  return uri.split('/').slice(3).join('/').replace('/:volume:', '/');
}
</script>

<template>
  <div class="bundle-review" aria-label="Knowledge bundles">
    <p class="bundle-summary" role="status">
      {{ bundles.length }} requested · {{ included }} included ·
      {{ bundles.length - included }} excluded
    </p>
    <div class="bundle-tools">
      <label class="bundle-search">
        <Search aria-hidden="true" />
        <input
          v-model="search"
          type="search"
          aria-label="Search knowledge bundles"
          placeholder="Search knowledge bundles…"
        />
      </label>
      <select v-model="filter" aria-label="Filter bundle decisions">
        <option value="all">All decisions</option>
        <option value="include">Included</option>
        <option value="exclude">Excluded</option>
      </select>
    </div>
    <p v-if="!visible.length" class="bundle-summary">No knowledge bundles match these filters.</p>
    <article
      v-for="bundle in visible"
      :key="bundle.bundle_asset_id"
      class="bundle-block"
      :class="{ 'bundle-block--excluded': action(bundle.bundle_asset_id) === 'exclude' }"
      :aria-label="bundle.logical_name"
    >
      <div class="bundle-header">
        <div class="bundle-title">
          <Folder aria-hidden="true" />
          <div>
            <h4>{{ bundle.logical_name }}</h4>
            <p v-if="bundle.description">{{ bundle.description }}</p>
          </div>
        </div>
        <div class="bundle-actions">
          <MarketplaceStatusBadge label="OKF bundle" tone="neutral" />
          <MarketplaceStatusBadge
            v-if="bundle.classification_code && bundle.classification_code !== 'UNCLASSIFIED'"
            :label="bundle.classification_code"
            tone="neutral"
          />
          <label v-if="editable" class="bundle-decision">
            <component
              :is="action(bundle.bundle_asset_id) === 'exclude' ? Ban : Check"
              aria-hidden="true"
            />
            <select
              :aria-label="`Bundle access for ${bundle.logical_name}`"
              :value="action(bundle.bundle_asset_id)"
              :disabled="busy || requested(bundle.bundle_asset_id) === 'exclude'"
              @change="
                emit(
                  'decision',
                  bundle.bundle_asset_id,
                  ($event.target as HTMLSelectElement).value as BundleDecision['action'],
                )
              "
            >
              <option value="include">Include</option>
              <option value="exclude">Exclude</option>
            </select>
          </label>
          <MarketplaceStatusBadge
            v-else
            :label="action(bundle.bundle_asset_id) === 'include' ? 'Included' : 'Excluded'"
            :tone="action(bundle.bundle_asset_id) === 'include' ? 'success' : 'danger'"
          />
        </div>
      </div>
      <dl class="bundle-metadata">
        <dt>Qualified name</dt>
        <dd>
          <code>{{ physicalName(bundle.qualified_name) }}</code>
        </dd>
        <dt>Source URI</dt>
        <dd>
          <code>{{ bundle.qualified_name }}</code>
        </dd>
        <dt>Published release</dt>
        <dd>{{ bundle.release_version }}</dd>
        <template v-if="requesterDecisions">
          <dt>Requester decision</dt>
          <dd>{{ requested(bundle.bundle_asset_id) === 'include' ? 'Include' : 'Exclude' }}</dd>
        </template>
      </dl>
      <p class="bundle-summary">
        {{
          action(bundle.bundle_asset_id) === 'include'
            ? 'Complete bundle included'
            : 'Complete bundle excluded'
        }}
        · All files and subdirectories
      </p>
    </article>
  </div>
</template>

<style scoped>
.bundle-review,
.bundle-block {
  display: grid;
  gap: var(--space-3);
}
.bundle-tools,
.bundle-header,
.bundle-title,
.bundle-actions,
.bundle-search,
.bundle-decision {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.bundle-tools,
.bundle-header,
.bundle-actions {
  flex-wrap: wrap;
  justify-content: space-between;
}
.bundle-title {
  align-items: flex-start;
  min-width: 0;
}
.bundle-search {
  flex: 1;
}
.bundle-search input {
  width: 100%;
}
.bundle-title svg,
.bundle-search svg,
.bundle-decision svg {
  flex: none;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.bundle-title h4,
.bundle-title p,
.bundle-summary,
.bundle-metadata,
.bundle-metadata dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.bundle-summary,
.bundle-title p,
.bundle-metadata dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.bundle-block {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-canvas);
}
.bundle-block--excluded {
  box-shadow: inset var(--border-width) 0 var(--status-danger);
}
.bundle-metadata {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--space-1) var(--space-3);
  align-items: baseline;
}
.bundle-tools input,
.bundle-tools select,
.bundle-decision select {
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  color: var(--fg-primary);
  background: var(--bg-surface);
}
@media (width <= 560px) {
  .bundle-metadata {
    grid-template-columns: minmax(0, 1fr);
  }
  .bundle-metadata dd {
    margin-bottom: var(--space-1);
  }
}
</style>
