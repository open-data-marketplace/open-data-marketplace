<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { CircleCheck, Info, TriangleAlert, Layers, ArrowRight } from '@lucide/vue';
import ScanPolicySummary from './ScanPolicySummary.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import {
  policyImpacts,
  liveScopeCounts,
  containerDecisions,
  type PolicyRead,
  type PreviewRead,
} from '../../services/sourceScanPolicies';
import { listDomains, type Domain } from '../../services/domains';
import { ApiError } from '../../services/auth';
import type { ScopeCountsRead } from '../../services/generated/scope_counts_read';
import type { AssetImpactPage } from '../../services/generated/asset_impact_page';
import type { ContainerPage } from '../../services/generated/container_page';
import type { SourceSystem } from '../../services/sourceSystems';
import type { SourceSystemSyncScheduleRead } from '../../services/generated/source_system_sync_schedule_read';
const props = defineProps<{
  source: SourceSystem;
  record: PolicyRead;
  preview?: PreviewRead;
  schedule: SourceSystemSyncScheduleRead | null;
  published: boolean;
  liveCountsSupported?: boolean;
}>();
// Live metadata totals never mutate the draft, inventory, Assets or publication preview.
const liveCounts = ref<ScopeCountsRead>();
const counting = ref(false);
const countsError = ref('');
const countsStale = ref(false);
let countsRequest = 0;
let countsController: AbortController | undefined;
const assignmentGroups = computed(() => {
  const current =
    liveCounts.value?.preview_token === props.preview?.token ? liveCounts.value : undefined;
  return props.liveCountsSupported && current
    ? current.domains.map((group) => ({ ...group, databases: 0 }))
    : (props.preview?.domain_summary ?? []).map((group) => ({ ...group, tables: 0, views: 0 }));
});
function liveCount(value: number) {
  // Unknown/incomplete metadata must never look like an exact zero or a count of new Assets.
  if (counting.value) return '…';
  if (
    !liveCounts.value ||
    countsError.value ||
    liveCounts.value.preview_token !== props.preview?.token
  )
    return 'Unknown';
  return liveCounts.value.status === 'partial' ? `≥ ${value}` : value;
}
async function refreshCounts() {
  // Abort obsolete browser requests and ignore late responses after navigation or a new review.
  countsController?.abort();
  const request = ++countsRequest;
  liveCounts.value = undefined;
  countsError.value = '';
  countsStale.value = false;
  counting.value = false;
  if (!props.liveCountsSupported || !props.preview) return;
  const token = props.preview.token;
  countsController = new AbortController();
  counting.value = true;
  try {
    const result = await liveScopeCounts(
      props.source.id,
      props.record.id,
      token,
      countsController.signal,
    );
    if (request === countsRequest && result.preview_token === props.preview?.token)
      liveCounts.value = result;
  } catch (caught) {
    if (request === countsRequest) {
      countsStale.value = caught instanceof ApiError && caught.status === 409;
      countsError.value =
        caught instanceof Error
          ? caught.message
          : 'Live metadata counts are unavailable. Retry or refresh the policy preview.';
    }
  } finally {
    if (request === countsRequest) counting.value = false;
  }
}
watch(
  () => [props.preview?.token, props.record.id, props.source.id, props.liveCountsSupported],
  refreshCounts,
  { immediate: true },
);
onBeforeUnmount(() => {
  countsRequest++;
  countsController?.abort();
});
const emit = defineEmits<{ mappings: [name?: string]; refreshPreview: [] }>();
const tab = ref<'domain_changes' | 'leaving_scope' | 'new_assets'>('domain_changes');
const domains = ref<Domain[]>([]);
const impacts = ref<AssetImpactPage>();
const candidates = ref<ContainerPage>();
const offset = ref(0);
const loading = ref(false);
const error = ref('');
let sequence = 0;
async function load() {
  // Review only unresolved catalog decisions; schema detail and imported status do not determine this worklist.
  if (!props.preview) return;
  const request = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    if (tab.value === 'new_assets') {
      const response = await containerDecisions(props.source.id, props.record.id, {
        offset: offset.value,
        limit: 10,
        kind: 'catalog',
        status: 'pending',
        eligible: false,
      });
      if (request === sequence) candidates.value = response;
    } else {
      const response = await policyImpacts(
        props.source.id,
        props.record.id,
        tab.value,
        offset.value,
      );
      if (request === sequence) impacts.value = response;
    }
  } catch (caught) {
    if (request === sequence)
      error.value = caught instanceof Error ? caught.message : 'Impact details unavailable.';
  } finally {
    if (request === sequence) loading.value = false;
  }
}
function domainLabel(kind: string, id?: number | null) {
  // Shared infrastructure is a deliberate assignment; Unassigned still needs accountable ownership.
  return kind === 'enterprise_shared'
    ? 'Enterprise shared'
    : kind === 'unassigned'
      ? 'Unassigned'
      : domains.value.find((d) => d.id === id)?.name ||
        (id === props.source.data_domain_id ? props.source.data_domain_name : null) ||
        `Data domain ${id}`;
}
function selectTab(next: typeof tab.value) {
  tab.value = next;
  offset.value = 0;
  void load();
}
function move(delta: number) {
  offset.value += delta;
  void load();
}
watch(() => props.preview, load);
onMounted(async () => {
  try {
    domains.value = await listDomains();
  } catch {
    /* IDs remain explicit if display names cannot be loaded. */
  }
  void load();
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'domain_changes', label: 'Domain changes', count: props.preview?.domain_changes ?? '—' },
    {
      id: 'leaving_scope',
      label: 'Leaving scan scope',
      count: props.preview?.leaving_assets ?? '—',
    },
    { id: 'new_assets', label: 'New assets', count: 'unknown' },
  ].map((item) => ({
    ...item,
    controlId: `scan-review-${item.id}-tab`,
    panelId: `scan-review-${item.id}-panel`,
  })),
);
</script>
<template>
  <div class="scan-review">
    <ScanPolicySummary :summary="preview?.summary" />
    <p
      v-if="
        record.catalog_review_enabled &&
        !record.scope_rules.some(
          (rule) => rule.enabled !== false && rule.kind === 'catalog' && rule.action === 'include',
        )
      "
      class="scan-notice scan-notice--warning"
      role="status"
    >
      This policy enables no catalogs for asset scanning. A scan will complete without importing
      assets. Publish at least one Include rule to enable asset scanning; catalog-name discovery
      remains available.
    </p>
    <div v-if="published" class="scan-notice scan-notice--success" role="status">
      <CircleCheck :size="20" /><strong
        >Version {{ record.version }} is published and immutable.</strong
      ><span>Future jobs use this policy. Editing the source creates a new draft version.</span>
    </div>
    <div v-else-if="!preview" class="scan-notice scan-notice--warning" role="alert">
      <TriangleAlert :size="20" /><span
        >The preview must be refreshed before publication. Draft, inventory or existing asset
        changes invalidate earlier reviews.</span
      >
    </div>
    <div
      v-else
      class="scan-notice"
      :class="preview.conflicts ? 'scan-notice--warning' : 'scan-notice--success'"
    >
      <component :is="preview.conflicts ? TriangleAlert : CircleCheck" :size="20" /><strong>{{
        preview.conflicts
          ? 'Conflicting containers are held out of import.'
          : 'Policy ready to apply.'
      }}</strong
      ><span
        >Excluded and undecided containers will not be imported. Pending names need an explicit
        decision or completed enumeration; counts may change after discovery.</span
      >
    </div>
    <section
      v-if="preview?.validation?.some((issue) => issue.blocking)"
      class="scan-notice scan-notice--warning"
      role="alert"
    >
      <strong>Resolve catalog rule overlaps before publication.</strong>
      <ul>
        <li
          v-for="(issue, index) in preview.validation.filter((item) => item.blocking)"
          :key="index"
        >
          {{ issue.message }}
          {{ (issue.rules ?? []).map((rule) => `${rule.name}: ${rule.expression}`).join('; ') }}
        </li>
      </ul>
      <button type="button" class="scan-text-button" @click="emit('mappings')">
        Correct catalog rules
      </button>
    </section>
    <div class="scan-review-layout">
      <div class="scan-review-main">
        <section class="scan-card" aria-labelledby="domain-preview-title">
          <h3 id="domain-preview-title">Domain assignment preview</h3>
          <p class="scan-muted">
            {{
              liveCountsSupported
                ? 'Live counts within published scan scope. Newly included catalogs can be counted by name, but child metadata is unavailable until publication. Excluded, pending and conflicting scope is held out. No assets are imported.'
                : 'Eligible discovered containers, including pending enumeration. Conflicts are held out.'
            }}
          </p>
          <template v-if="liveCountsSupported">
            <button
              type="button"
              class="scan-text-button"
              :disabled="counting || !preview"
              @click="countsStale ? emit('refreshPreview') : refreshCounts()"
            >
              {{
                counting
                  ? 'Counting live metadata…'
                  : countsStale
                    ? 'Refresh policy preview'
                    : 'Refresh live counts'
              }}
            </button>
            <p v-if="counting" class="scan-muted" role="status">
              Reading schema and table names from the source. This does not wait for a scan worker.
            </p>
            <p v-else-if="countsError" class="scan-notice scan-notice--warning" role="alert">
              {{ countsError }}
            </p>
            <p v-else-if="liveCounts?.status === 'partial'" class="scan-muted" role="status">
              Partial metadata coverage: ≥ means at least this many. Some listings were unavailable
              or incomplete. Refresh to retry.
            </p>
            <p v-else-if="liveCounts" class="scan-muted" role="status">
              Counts reflect metadata visible to this connection and may change before scanning.
              Tables and views are counted separately; column metadata is not requested.
            </p>
          </template>
          <div class="scan-table-scroll">
            <table class="scan-table">
              <thead>
                <tr>
                  <th>Data domain</th>
                  <th>Catalogs</th>
                  <th v-if="!liveCountsSupported">Databases</th>
                  <th>Schemas</th>
                  <th v-if="liveCountsSupported">Tables</th>
                  <th v-if="liveCountsSupported">Views</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="group in assignmentGroups"
                  :key="`${group.domain_kind}:${group.domain_id}`"
                >
                  <td>{{ domainLabel(group.domain_kind, group.domain_id) }}</td>
                  <td>
                    {{ liveCountsSupported ? liveCount(group.catalogs ?? 0) : group.catalogs || 0 }}
                  </td>
                  <td v-if="!liveCountsSupported">{{ group.databases || 0 }}</td>
                  <td>
                    {{ liveCountsSupported ? liveCount(group.schemas ?? 0) : group.schemas || 0 }}
                  </td>
                  <td v-if="liveCountsSupported">{{ liveCount(group.tables ?? 0) }}</td>
                  <td v-if="liveCountsSupported">{{ liveCount(group.views ?? 0) }}</td>
                </tr>
                <tr v-if="!assignmentGroups.length">
                  <td :colspan="liveCountsSupported ? 5 : 4">
                    {{
                      counting
                        ? 'Loading live metadata counts…'
                        : countsError
                          ? 'Live counts are unavailable.'
                          : liveCounts?.status === 'partial'
                            ? 'Eligible metadata totals are unknown until listings complete.'
                            : 'No eligible discovered containers in this preview.'
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
        <section class="scan-card" aria-labelledby="asset-impact-title">
          <h3 id="asset-impact-title">Changes to existing assets</h3>
          <MarketplacePageNavigation
            scope="section"
            :items="pageNavigationItems"
            :active-id="tab"
            mode="tabs"
            @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
            aria-label="Scan impact views"
          />
          <div
            :id="`scan-review-${tab}-panel`"
            role="tabpanel"
            :aria-labelledby="`scan-review-${tab}-tab`"
          >
            <p v-if="loading" role="status">Loading impact details…</p>
            <p v-if="error" class="scan-notice scan-notice--error" role="alert">
              {{ error }} <button type="button" @click="load">Retry</button>
            </p>
            <template v-if="tab === 'new_assets'"
              ><p class="scan-notice">
                <Info :size="18" /><span
                  >Review the catalogs below and explicitly include or exclude each one before
                  publishing. Unresolved catalogs will not be scanned. The number of new assets
                  remains unknown until a metadata scan.</span
                >
              </p>
              <ul
                class="scan-candidate-list"
                aria-label="Catalogs requiring review"
                :aria-busy="loading"
              >
                <li v-for="container in candidates?.items || []" :key="container.id">
                  <span class="scan-candidate-name"
                    ><Layers :size="16" aria-hidden="true" />
                    <strong>{{ container.name }}</strong></span
                  >
                  <button
                    type="button"
                    class="scan-text-button"
                    :aria-label="`Review mapping for ${container.name}`"
                    @click="emit('mappings', container.name)"
                  >
                    Review mapping <ArrowRight :size="14" aria-hidden="true" />
                  </button>
                </li>
              </ul>
              <p v-if="!loading && !error && !candidates?.total" class="scan-muted">
                No catalogs need an Include or Exclude decision in this preview.
              </p></template
            >
            <div v-else class="scan-table-scroll">
              <table class="scan-table">
                <thead>
                  <tr>
                    <th>Asset</th>
                    <th>Current domain</th>
                    <th>{{ tab === 'domain_changes' ? 'New domain' : 'Decision' }}</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="asset in impacts?.items || []" :key="asset.id">
                    <td>
                      <a
                        :href="`#assets/${asset.id}`"
                        :title="asset.qualified_name || asset.name"
                        >{{ asset.name }}</a
                      >
                    </td>
                    <td>{{ domainLabel(asset.current_domain_kind, asset.current_domain_id) }}</td>
                    <td>
                      {{
                        tab === 'domain_changes'
                          ? domainLabel(asset.new_domain_kind, asset.new_domain_id)
                          : 'Leaving scan scope'
                      }}
                    </td>
                    <td>
                      <small>{{ asset.reason }}</small
                      ><button
                        type="button"
                        class="scan-text-button"
                        @click="emit('mappings', asset.container_name || undefined)"
                      >
                        Review mappings
                      </button>
                    </td>
                  </tr>
                  <tr v-if="!loading && !impacts?.total">
                    <td colspan="4">
                      No
                      {{
                        tab === 'domain_changes' ? 'domain changes' : 'assets leaving scan scope'
                      }}.
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div
              v-if="(tab === 'new_assets' ? candidates?.total : impacts?.total) || 0"
              class="scan-pagination"
            >
              <span
                >{{ offset + 1 }}–{{
                  Math.min(
                    offset + 10,
                    (tab === 'new_assets' ? candidates?.total : impacts?.total) || 0,
                  )
                }}
                of {{ tab === 'new_assets' ? candidates?.total : impacts?.total }}</span
              ><button
                type="button"
                class="secondary-button"
                :disabled="!offset || loading"
                @click="move(-10)"
              >
                Previous</button
              ><button
                type="button"
                class="secondary-button"
                :disabled="
                  offset + 10 >=
                    ((tab === 'new_assets' ? candidates?.total : impacts?.total) || 0) || loading
                "
                @click="move(10)"
              >
                Next
              </button>
            </div>
            <p class="scan-preservation">
              <Info :size="17" aria-hidden="true" /> Excluded existing assets retain their history,
              lifecycle and relationships. They leave normal discovery results; re-inclusion reuses
              their identities.
            </p>
          </div>
        </section>
      </div>
      <aside class="scan-review-aside">
        <section class="scan-card">
          <h3>Scan policy</h3>
          <dl class="scan-policy-facts">
            <dt>Version</dt>
            <dd>{{ record.version }}</dd>
            <dt>Default scope</dt>
            <dd>
              {{
                record.default_scan_action === 'include'
                  ? 'Include unless excluded'
                  : 'Exclude unless included'
              }}
            </dd>
            <dt>Unmatched domain</dt>
            <dd>
              {{
                record.unmatched_domain_action === 'source_default'
                  ? domainLabel(
                      source.data_domain_id ? 'domain' : 'enterprise_shared',
                      source.data_domain_id,
                    )
                  : 'Unassigned'
              }}
            </dd>
            <dt>Schedule</dt>
            <dd>
              {{
                !schedule?.is_enabled
                  ? 'Automatic scans disabled'
                  : schedule.cron_expression
                    ? `${schedule.cron_expression} (${schedule.timezone})`
                    : `Every ${schedule.interval_minutes} minutes (${schedule.timezone})`
              }}
            </dd>
          </dl>
          <p class="scan-preservation">
            <Info :size="17" />New matching containers follow saved rules. Otherwise, the policy
            defaults apply.
          </p>
        </section>
        <section
          v-if="(preview?.summary?.pending || 0) + (preview?.conflicts || 0) > 0"
          class="scan-card scan-attention"
        >
          <h3><TriangleAlert :size="20" /> Needs review</h3>
          <p>
            {{ preview?.summary?.pending || 0 }} pending review ·
            {{ preview?.conflicts || 0 }} conflicting containers.
          </p>
          <button type="button" class="scan-text-button" @click="emit('mappings')">
            Review affected mappings →
          </button>
        </section>
        <section class="scan-card">
          <h3>Before you apply</h3>
          <p>
            Publishing recalculates existing asset eligibility and inherited assignments. Explicit
            asset overrides are preserved.
          </p>
          <p>
            Save policy publishes without starting a scan. Apply policy & start scan also queues an
            import.
          </p>
        </section>
      </aside>
    </div>
  </div>
</template>
