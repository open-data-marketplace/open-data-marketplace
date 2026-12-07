<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue';
import { ChevronDown, FileText, Filter, Layers, Shield, UserRound } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { groupActivity, groupRuns } from '../../services/sourceFilterGroups';
import type { ActivityCategory } from '../../services/sourceFilterGroups';
import type { FilterGroupPolicyRead } from '../../services/generated/filter_group_policy_read';
import type { GroupActivity } from '../../services/generated/group_activity';
import type { GroupActivityDetail } from '../../services/generated/group_activity_detail';
import type { GroupActivityFilter } from '../../services/generated/group_activity_filter';
import type { GroupRunRead } from '../../services/generated/group_run_read';
import { scanDate, scanStatus, scanStatuses, scanTone } from './scanHistory';
const props = defineProps<{
  sourceId: number;
  groupId: number;
  policies: FilterGroupPolicyRead[];
  policiesLoading: boolean;
}>();
const emit = defineEmits<{ view: [policy: FilterGroupPolicyRead] }>();
const id = useId();
const category = ref<ActivityCategory>('all');
const categories: AppSelectOption<ActivityCategory>[] = [
  { value: 'all', label: 'All activity' },
  { value: 'filter_policies', label: 'Filter policies' },
  { value: 'filter_group', label: 'Filter Group' },
  { value: 'authorized_users', label: 'Authorized users' },
];
const pageSize = 20;
const activity = ref<GroupActivity[]>([]);
const activityOffset = ref(0);
const activityMore = ref(false);
const activityLoading = ref(true);
const activityError = ref('');
const expanded = ref(new Set<number>());
const runs = ref<GroupRunRead[]>([]);
const runsOffset = ref(0);
const runsMore = ref(false);
const runsLoading = ref(true);
const runsError = ref('');
const versions = computed(() =>
  props.policies
    .filter((policy) => policy.status === 'published')
    .sort((left, right) => right.version - left.version),
);
let alive = true;
let activityController: AbortController | undefined;
let runsController: AbortController | undefined;
async function loadActivity() {
  // One lookahead row makes older events reachable without inventing a total across filtered pages.
  activityController?.abort();
  const controller = new AbortController();
  activityController = controller;
  activity.value = [];
  expanded.value = new Set();
  activityLoading.value = true;
  activityError.value = '';
  try {
    const result = await groupActivity(
      props.sourceId,
      props.groupId,
      activityOffset.value,
      category.value,
      controller.signal,
      pageSize + 1,
    );
    if (alive && !controller.signal.aborted) {
      activity.value = result.slice(0, pageSize);
      activityMore.value = result.length > pageSize;
    }
  } catch (caught) {
    if (alive && !controller.signal.aborted)
      activityError.value =
        caught instanceof Error ? caught.message : 'Audit activity could not be loaded.';
  } finally {
    if (alive && !controller.signal.aborted) activityLoading.value = false;
  }
}
async function loadRuns() {
  // The source header's latest scan is independent; only this group's persisted results enter this section.
  runsController?.abort();
  const controller = new AbortController();
  runsController = controller;
  runs.value = [];
  runsLoading.value = true;
  runsError.value = '';
  try {
    const result = await groupRuns(
      props.sourceId,
      props.groupId,
      runsOffset.value,
      controller.signal,
      pageSize + 1,
    );
    if (alive && !controller.signal.aborted) {
      runs.value = result.slice(0, pageSize);
      runsMore.value = result.length > pageSize;
    }
  } catch (caught) {
    if (alive && !controller.signal.aborted)
      runsError.value =
        caught instanceof Error ? caught.message : 'Scan results could not be loaded.';
  } finally {
    if (alive && !controller.signal.aborted) runsLoading.value = false;
  }
}
function toggle(eventId: number) {
  // Native buttons retain keyboard focus while their recorded detail row expands in place.
  const next = new Set(expanded.value);
  if (next.has(eventId)) next.delete(eventId);
  else next.add(eventId);
  expanded.value = next;
}
function snapshots(detail: GroupActivityDetail): { label: string; value: GroupActivityFilter }[] {
  // Missing sides stay missing; only captured before/after snapshots are presented.
  const values = [];
  if (detail.before_filter)
    values.push({ label: detail.kind === 'edited' ? 'Before' : '', value: detail.before_filter });
  if (detail.after_filter)
    values.push({ label: detail.kind === 'edited' ? 'After' : '', value: detail.after_filter });
  return values;
}
function target(value?: string | null) {
  // Historical target codes remain readable without implying a supported current connector choice.
  return value === 'catalog'
    ? 'Catalog'
    : value === 'schema'
      ? 'Schema'
      : value === 'database'
        ? 'Database'
        : value === 'table'
          ? 'Table'
          : (value ?? 'Target not recorded');
}
function match(value?: string | null) {
  // Match labels align with the exclusion editor while unknown historical values remain visible.
  return value === 'regex'
    ? 'Regex (bounded)'
    : value === 'glob'
      ? 'Glob'
      : value === 'exact'
        ? 'Exact'
        : (value ?? 'Match type not recorded');
}
function statusFor(value: string) {
  // Reuse Source System scan labels and colors, while leaving future recorded status codes readable.
  const known = scanStatuses.find((status) => status === value);
  return {
    label: known ? scanStatus(known) : value,
    tone: known ? scanTone(known) : 'neutral',
  } as const;
}
function activityPage(step: number) {
  activityOffset.value = Math.max(0, activityOffset.value + step * pageSize);
  void loadActivity();
}
function runsPage(step: number) {
  runsOffset.value = Math.max(0, runsOffset.value + step * pageSize);
  void loadRuns();
}
watch(category, () => {
  activityOffset.value = 0;
  void loadActivity();
});
watch(
  () => [props.sourceId, props.groupId],
  () => {
    // Clear all prior-group data immediately, then ignore any result from its aborted requests.
    activityOffset.value = 0;
    runsOffset.value = 0;
    activity.value = [];
    runs.value = [];
    expanded.value = new Set();
    activityController?.abort();
    runsController?.abort();
    if (category.value !== 'all') category.value = 'all';
    else void loadActivity();
    void loadRuns();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  alive = false;
  activityController?.abort();
  runsController?.abort();
});
</script>
<template>
  <section aria-label="Filter Group history" class="mg-history-panels">
    <section class="mg-card" aria-label="Filter policy history">
      <h3>Filter policy history</h3>
      <p v-if="policiesLoading" role="status">Loading filter policy history…</p>
      <p v-else-if="!versions.length" class="mg-history-empty">
        No filter policy versions recorded for this mapping group.
      </p>
      <ul v-else class="mg-policy-versions">
        <li v-for="policy in versions" :key="policy.id">
          <strong>Version {{ policy.version }}</strong
          ><MarketplaceStatusBadge label="Saved" tone="success" /><span class="mg-policy-count"
            >{{ policy.settings.scope_rules?.length ?? 0 }}
            {{ policy.settings.scope_rules?.length === 1 ? 'exclusion' : 'exclusions' }}</span
          >
          <button
            class="button button-secondary save-button"
            type="button"
            :aria-label="`View filters for version ${policy.version}`"
            @click="emit('view', policy)"
          >
            View filters
          </button>
        </li>
      </ul>
    </section>
    <section class="mg-card" aria-label="Audit activity" :aria-busy="activityLoading">
      <header class="mg-history-section-heading">
        <h3>Audit activity</h3>
        <AppSelect
          :id="`${id}-category`"
          v-model="category"
          label="Activity type"
          :options="categories"
          label-hidden
          size="compact"
        />
      </header>
      <p v-if="activityLoading" role="status">Loading audit activity…</p>
      <RetryNotice v-else-if="activityError" :message="activityError" @retry="loadActivity" />
      <p v-else-if="!activity.length" class="mg-history-empty">
        {{
          category === 'all'
            ? 'No audit activity recorded for this mapping group.'
            : 'No matching activity for this category.'
        }}
      </p>
      <MarketplaceTableSurface
        v-else
        label="Filter Group audit activity"
        compact
        class="mg-history-table"
      >
        <thead>
          <tr>
            <th scope="col">Change</th>
            <th scope="col">Changed by</th>
            <th scope="col">Date and time</th>
            <th scope="col"><span class="sr-only">Details</span></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="item in activity" :key="item.id">
            <tr>
              <td>
                <div class="mg-history-change">
                  <Filter
                    v-if="item.category === 'filter_policies' && item.label?.includes('exclusion')"
                    :size="18"
                    aria-hidden="true"
                  /><FileText
                    v-else-if="item.category === 'filter_policies'"
                    :size="18"
                    aria-hidden="true"
                  /><UserRound
                    v-else-if="item.category === 'authorized_users'"
                    :size="18"
                    aria-hidden="true"
                  /><Shield
                    v-else-if="item.label?.includes('access')"
                    :size="18"
                    aria-hidden="true"
                  /><Layers v-else :size="18" aria-hidden="true" /><span
                    ><strong>{{ item.label ?? item.summary }}</strong
                    ><small v-if="item.policy_version != null"
                      >Version {{ item.policy_version }}</small
                    ></span
                  >
                </div>
              </td>
              <td>{{ item.actor }}</td>
              <td>
                <time :datetime="item.timestamp">{{ scanDate(item.timestamp) }}</time>
              </td>
              <td>
                <button
                  v-if="item.details?.length"
                  class="mg-icon-button"
                  type="button"
                  :aria-label="`${expanded.has(item.id) ? 'Hide' : 'Show'} details for ${item.label ?? item.summary}, event ${item.id}`"
                  :aria-expanded="expanded.has(item.id)"
                  :aria-controls="`${id}-event-${item.id}`"
                  @click="toggle(item.id)"
                >
                  <ChevronDown
                    :size="18"
                    aria-hidden="true"
                    :class="{ 'mg-history-expanded': expanded.has(item.id) }"
                  />
                </button>
              </td>
            </tr>
            <tr
              v-if="expanded.has(item.id)"
              :id="`${id}-event-${item.id}`"
              class="mg-history-detail-row"
            >
              <td colspan="4">
                <div class="mg-history-event-detail">
                  <h4>Recorded changes</h4>
                  <ul>
                    <li v-for="(detail, position) in item.details" :key="position">
                      <strong>{{ detail.label }}</strong>
                      <div
                        v-for="(snapshot, side) in snapshots(detail)"
                        :key="side"
                        class="mg-history-filter-snapshot"
                        :class="{ 'mg-history-filter-snapshot--edited': detail.kind === 'edited' }"
                      >
                        <span v-if="snapshot.label">{{ snapshot.label }}:</span
                        ><span>{{ snapshot.value.name ?? 'Filter name not recorded' }}</span
                        ><code v-if="snapshot.value.expression != null">{{
                          snapshot.value.expression
                        }}</code
                        ><span v-else>Expression not recorded</span
                        ><small
                          >{{ target(snapshot.value.target) }} · {{ match(snapshot.value.match)
                          }}{{ snapshot.value.enabled === false ? ' · Disabled' : '' }}</small
                        ><small v-if="snapshot.value.parent_identity"
                          >Within {{ snapshot.value.parent_identity }}</small
                        >
                      </div>
                      <div v-if="detail.kind === 'field'" class="mg-history-field-change">
                        <span>Before: {{ detail.before_text ?? 'Not recorded' }}</span
                        ><span>After: {{ detail.after_text ?? 'Not recorded' }}</span>
                      </div>
                    </li>
                  </ul>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </MarketplaceTableSurface>
      <footer
        v-if="!activityLoading && !activityError && (activityOffset || activityMore)"
        class="mg-history-pager"
      >
        <span>Activity {{ activityOffset + 1 }}–{{ activityOffset + activity.length }}</span>
        <div>
          <button
            class="button button-secondary save-button"
            type="button"
            :disabled="activityLoading || !activityOffset"
            @click="activityPage(-1)"
          >
            Newer activity</button
          ><button
            class="button button-secondary save-button"
            type="button"
            :disabled="activityLoading || !activityMore"
            @click="activityPage(1)"
          >
            Older activity
          </button>
        </div>
      </footer>
    </section>
    <section class="mg-card" aria-label="Scan results" :aria-busy="runsLoading">
      <h3>Scan results</h3>
      <p v-if="runsLoading" role="status">Loading scan results…</p>
      <RetryNotice v-else-if="runsError" :message="runsError" @retry="loadRuns" />
      <p v-else-if="!runs.length" class="mg-history-empty">
        No scan results recorded for this mapping group.
      </p>
      <template v-else
        ><MarketplaceTableSurface label="Filter Group scan results" compact class="mg-history-table"
          ><thead>
            <tr>
              <th scope="col">Scan</th>
              <th scope="col">Status</th>
              <th scope="col">Created</th>
              <th scope="col">Updated</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <th scope="row">Run {{ run.id }}</th>
              <td>
                <MarketplaceStatusBadge
                  :label="statusFor(run.status).label"
                  :tone="statusFor(run.status).tone"
                />
              </td>
              <td>{{ run.results.assets_created }}</td>
              <td>{{ run.results.assets_updated }}</td>
            </tr>
          </tbody></MarketplaceTableSurface
        >
        <footer class="mg-history-pager">
          <a :href="`#admin/technical-metadata/source-systems/${sourceId}/history`"
            >View source scan history</a
          >
          <div v-if="runsOffset || runsMore">
            <button
              class="button button-secondary save-button"
              type="button"
              :disabled="runsLoading || !runsOffset"
              @click="runsPage(-1)"
            >
              Newer scan results</button
            ><button
              class="button button-secondary save-button"
              type="button"
              :disabled="runsLoading || !runsMore"
              @click="runsPage(1)"
            >
              Older scan results
            </button>
          </div>
        </footer></template
      >
    </section>
  </section>
</template>
<style scoped>
/* Reuse Marketplace cards and tables with the compact density of the History reference. */
.mg-history-panels {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
}
.mg-history-panels h3 {
  margin: 0 0 var(--space-3);
}
.mg-history-section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.mg-history-section-heading h3 {
  margin: 0;
}
.mg-history-section-heading :deep(.app-select) {
  width: var(--space-10);
  min-width: calc(var(--space-10) * 3);
}
.mg-policy-versions {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.mg-policy-versions li {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-1) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
}
.mg-policy-count {
  padding-inline-start: var(--space-4);
  border-inline-start: var(--border-width) solid var(--border-default);
}
.mg-policy-versions button {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
  margin-inline-start: auto;
}
.mg-history-empty {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.mg-history-table {
  border: 0;
  border-radius: var(--radius-sm);
}
.mg-history-table :deep(table) {
  min-width: var(--tag-table-width);
  table-layout: auto;
}
.mg-history-table :deep(th),
.mg-history-table :deep(td) {
  height: auto;
  padding: var(--space-1) var(--space-3);
  font-size: var(--font-size-caption);
}
.mg-history-table :deep(thead) {
  background: var(--bg-subtle);
}
.mg-history-table :deep(thead th) {
  color: var(--fg-heading);
}
.mg-history-table :deep(td:nth-child(2)),
.mg-history-table :deep(td:nth-child(3)) {
  white-space: nowrap;
}
.mg-history-change {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}
.mg-history-change svg {
  flex: none;
  margin-top: var(--space-1);
}
.mg-history-change span {
  display: grid;
}
.mg-history-change small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.mg-history-table .mg-icon-button {
  min-width: var(--space-5);
  min-height: var(--space-5);
  padding: 0;
  border-color: transparent;
  background: transparent;
}
.mg-history-expanded {
  transform: rotate(180deg);
}
.mg-history-detail-row td {
  padding: var(--space-2) var(--space-3) var(--space-3);
}
.mg-history-event-detail {
  padding: var(--space-3);
  border-inline-start: var(--focus-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  overflow-wrap: anywhere;
}
.mg-history-event-detail h4 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
}
.mg-history-event-detail ul {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding-inline-start: var(--space-4);
}
.mg-history-event-detail li {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.mg-history-filter-snapshot--edited {
  flex-basis: 100%;
}
.mg-history-filter-snapshot {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-1);
}
.mg-history-filter-snapshot code {
  padding-inline: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.mg-history-filter-snapshot small {
  color: var(--fg-secondary);
}
.mg-history-field-change {
  display: grid;
  gap: var(--space-1);
  margin-top: var(--space-1);
}
.mg-history-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-3);
  font-size: var(--font-size-small);
  color: var(--fg-secondary);
}
.mg-history-pager > div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
</style>
