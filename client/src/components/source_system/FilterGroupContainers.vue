<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ChevronDown, ChevronRight, Database, Layers, LockKeyhole } from '@lucide/vue';
import FilterGroupDecisionPopover from './FilterGroupDecisionPopover.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import {
  filterGroupDecisions,
  type GroupRead,
  type FilterGroupPage,
} from '../../services/sourceFilterGroups';
import type { FilterGroupDecision } from '../../services/generated/filter_group_decision';
const props = defineProps<{
  sourceId: number;
  group: GroupRead;
  domainName: (id: number | null) => string;
  refresh: number;
}>();
const page = ref<FilterGroupPage>();
const search = ref('');
const status = ref('');
const context = ref(false);
const offset = ref(0);
const expanded = ref<Record<string, FilterGroupPage>>({});
const childOffsets = ref<Record<string, number>>({});
const expanding = ref<Record<string, boolean>>({});
const loading = ref(false);
const error = ref('');
let serial = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
const visible = computed(() =>
  (page.value?.items ?? []).flatMap((row) => [
    row,
    ...(expanded.value[row.container.canonical_identity]?.items ?? []),
  ]),
);
async function load() {
  // The overview always reads published scope; drafts belong exclusively to Additional filters.
  const id = ++serial;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  childOffsets.value = {};
  expanding.value = {};
  expanded.value = {};
  try {
    const result = await filterGroupDecisions(
      props.sourceId,
      props.group.id,
      {
        search: search.value,
        status: status.value,
        offset: offset.value,
        context: context.value,
        ...(!search.value && !status.value ? { parent_identity: '__root__' } : {}),
      },
      controller.signal,
    );
    if (id === serial) page.value = result;
  } catch (caught) {
    if (id === serial && !controller.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Unable to load decisions.';
  } finally {
    if (id === serial) loading.value = false;
  }
}
async function expand(row: FilterGroupDecision, next?: number) {
  // Exact-parent expansion preserves the catalog hierarchy; stale searches cannot attach old schemas.
  const key = row.container.canonical_identity;
  if (expanded.value[key] && next === undefined) {
    delete expanded.value[key];
    delete childOffsets.value[key];
    return;
  }
  const group = props.group.id;
  const generation = serial;
  expanding.value[key] = true;
  try {
    const result = await filterGroupDecisions(props.sourceId, group, {
      parent_identity: key,
      offset: next ?? 0,
      context: context.value,
    });
    if (group === props.group.id && generation === serial) {
      expanded.value[key] = result;
      childOffsets.value[key] = next ?? 0;
    }
  } catch (caught) {
    if (generation === serial)
      error.value = caught instanceof Error ? caught.message : 'Unable to expand catalog.';
  } finally {
    if (generation === serial) delete expanding.value[key];
  }
}
watch(
  () => [props.group.id, props.group.active_policy_id, props.refresh],
  () => {
    offset.value = 0;
    void load();
  },
  { immediate: true },
);
watch([search, status, context], () => {
  offset.value = 0;
  clearTimeout(timer);
  timer = setTimeout(load, 250);
});
onBeforeUnmount(() => {
  serial++;
  controller?.abort();
  clearTimeout(timer);
});
</script>
<template>
  <section aria-label="Catalogs and schemas overview">
    <!-- Browsing changes only this view; all filter configuration stays in Additional filters. -->
    <div class="mg-toolbar mg-container-toolbar">
      <label class="mg-search"
        >Search catalogs and schemas<input
          v-model="search"
          type="search"
          placeholder="Catalog or schema name"
      /></label>
      <label
        >Scan status<select v-model="status">
          <option value="">All statuses</option>
          <option value="included">Included</option>
          <option value="excluded">Excluded</option>
          <option value="pending">Pending</option>
          <option value="conflicting">Conflicting</option>
        </select></label
      >
      <label v-if="group.capabilities.administer" class="mg-checkbox"
        ><input v-model="context" type="checkbox" />Show other source catalogs</label
      >
    </div>
    <p v-if="loading" role="status">Loading catalogs and schemas…</p>
    <p v-if="Object.values(expanding).some(Boolean)" role="status">Loading schemas…</p>
    <p v-if="error" role="alert" class="mg-error">
      {{ error }} <button class="button button-secondary" type="button" @click="load">Retry</button>
    </p>
    <!-- Preserve readable columns and keyboard scrolling at narrow widths using the shared table surface. -->
    <MarketplaceTableSurface
      v-if="page"
      label="Catalogs and schemas in scope"
      class="mg-container-table"
      compact
    >
      <caption class="sr-only">
        Read-only published scan scope for catalogs and schemas
      </caption>
      <thead>
        <tr>
          <th scope="col">Container</th>
          <th scope="col">Scan status</th>
          <th scope="col">Data Domain</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in visible"
          :key="row.container.canonical_identity"
          :class="{ 'mg-muted': !row.decision.eligible }"
        >
          <th scope="row">
            <div class="mg-container-name" :class="{ 'mg-child': row.container.kind === 'schema' }">
              <button
                v-if="row.children_count && !search && !status"
                type="button"
                class="mg-icon-button"
                :aria-label="`Expand ${row.container.name}`"
                :aria-expanded="!!expanded[row.container.canonical_identity]"
                :aria-busy="!!expanding[row.container.canonical_identity]"
                :disabled="!!expanding[row.container.canonical_identity]"
                @click="expand(row)"
              >
                <ChevronDown
                  v-if="expanded[row.container.canonical_identity]"
                  :size="16"
                /><ChevronRight v-else :size="16" /></button
              ><LockKeyhole
                v-if="row.access === 'platform_locked'"
                :size="16"
                aria-hidden="true"
              /><Layers
                v-else-if="row.container.kind === 'schema'"
                :size="16"
                aria-hidden="true"
              /><Database v-else :size="16" aria-hidden="true" /><span class="mg-container-label">{{
                row.container.name
              }}</span
              ><small class="mg-container-kind">{{ row.container.kind }}</small>
            </div>
          </th>
          <td>
            <FilterGroupDecisionPopover :row="row" :group="group" :domain-name="domainName" />
          </td>
          <td>
            {{
              row.decision.domain_kind === 'domain'
                ? domainName(row.decision.domain_id ?? null)
                : row.decision.domain_kind === 'enterprise_shared'
                  ? 'Enterprise shared'
                  : 'Unassigned'
            }}
          </td>
        </tr>
        <tr v-if="!visible.length">
          <td colspan="3">
            No catalogs or schemas match this view.
            {{
              group.scope_count
                ? 'Adjust the filters or review the connected source inclusion.'
                : 'The connected source inclusion has no matching catalogs.'
            }}
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <div v-for="(children, key) in expanded" :key="key" class="mg-pager">
      <template v-if="children.total > 30"
        ><span
          >Schemas in {{ String(key).split('/').slice(-1)[0] }}:
          {{ (childOffsets[key] ?? 0) + 1 }}–{{
            (childOffsets[key] ?? 0) + children.items.length
          }}
          of {{ children.total }}</span
        ><button
          type="button"
          class="button button-secondary"
          :disabled="!childOffsets[key]"
          @click="
            expand(
              page!.items.find((row) => row.container.canonical_identity === key)!,
              Math.max(0, (childOffsets[key] ?? 0) - 30),
            )
          "
        >
          Previous schemas</button
        ><button
          type="button"
          class="button button-secondary"
          :disabled="(childOffsets[key] ?? 0) + 30 >= children.total"
          @click="
            expand(
              page!.items.find((row) => row.container.canonical_identity === key)!,
              (childOffsets[key] ?? 0) + 30,
            )
          "
        >
          Next schemas
        </button></template
      >
    </div>
    <div v-if="page" class="mg-pager">
      <span
        >{{ page.total ? offset + 1 : 0 }}–{{ offset + (page.items.length ?? 0) }} of
        {{ page.total }} matching {{ search || status ? 'items' : 'catalogs' }}</span
      ><button
        type="button"
        class="button button-secondary"
        :disabled="offset === 0 || loading"
        @click="
          offset = Math.max(0, offset - 30);
          load();
        "
      >
        Previous</button
      ><button
        type="button"
        class="button button-secondary"
        :disabled="offset + 30 >= page.total || loading"
        @click="
          offset += 30;
          load();
        "
      >
        Next
      </button>
    </div>
  </section>
</template>
