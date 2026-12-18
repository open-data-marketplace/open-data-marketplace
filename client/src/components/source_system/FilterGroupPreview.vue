<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { useId } from 'vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { previewGroupFilter } from '../../services/sourceFilterGroups';
import type { FilterPreviewInput } from '../../services/generated/filter_preview_input';
import type { FilterPreviewRead } from '../../services/generated/filter_preview_read';
const props = defineProps<{
  sourceId: number;
  groupId: number;
  groupName: string;
  request: FilterPreviewInput;
}>();
const emit = defineEmits<{ close: [] }>();
const result = ref<FilterPreviewRead>();
const loading = ref(true);
const error = ref('');
const id = useId();
const tab = ref<'excluded' | 'included'>('excluded');
let controller: AbortController | undefined;
let alive = true;
const current = computed(() => result.value?.[tab.value]);
const tabs = computed(() =>
  (['excluded', 'included'] as const).map((key) => ({
    key,
    label: key === 'excluded' ? 'Excluded' : 'Included',
    count: result.value?.[key].count ?? `${result.value?.[key].known_count ?? 0} known`,
  })),
);
async function load() {
  // Closing or replacing the dialog aborts its request and prevents stale results from appearing.
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  loading.value = true;
  error.value = '';
  try {
    const value = await previewGroupFilter(props.sourceId, props.groupId, props.request, signal);
    if (alive && !signal.aborted) result.value = value;
  } catch (caught) {
    if (alive && !signal.aborted)
      error.value =
        caught instanceof Error ? caught.message : 'Filter preview could not be loaded.';
  } finally {
    if (alive && !signal.aborted) loading.value = false;
  }
}
onMounted(load);
onBeforeUnmount(() => {
  alive = false;
  controller?.abort();
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    id: item.key,
    label: item.label,
    count: item.count,
    controlId: `${id}-${item.key}`,
    panelId: `${id}-results`,
  })),
);
</script>
<template>
  <MarketplaceDialog
    class="filter-preview"
    title="Filter preview"
    :description="`${request.candidate.name} · ${groupName}`"
    wide
    @close="emit('close')"
  >
    <p v-if="loading" role="status">
      Evaluating this filter against known metadata in the group scope…
    </p>
    <RetryNotice v-else-if="error" :message="error" @retry="load" />
    <template v-else-if="result">
      <p class="filter-preview-context">
        {{ result.population }}. Each asset is counted once.
        <span v-if="result.snapshot_at"
          >Metadata last observed {{ new Date(result.snapshot_at).toLocaleString() }}.</span
        >
      </p>
      <p v-if="result.notice" class="filter-preview-notice" role="status">{{ result.notice }}</p>
      <MarketplacePageNavigation
        scope="section"
        as="div"
        aria-label="Preview results"
        :items="pageNavigationItems"
        :active-id="tab"
        mode="tabs"
        @select="(id) => (tab = id as typeof tab)"
      />
      <div
        class="filter-preview-results"
        tabindex="0"
        role="tabpanel"
        :id="`${id}-results`"
        :aria-labelledby="`${id}-${tab}`"
      >
        <table>
          <thead>
            <tr>
              <th v-if="result.target !== 'database'" scope="col">Catalog</th>
              <th
                v-if="
                  result.target === 'schema' ||
                  result.target === 'database' ||
                  result.target === 'table'
                "
                scope="col"
              >
                {{ result.namespace_label }}
              </th>
              <th v-if="result.target === 'table'" scope="col">Table</th>
              <th v-if="tab === 'excluded'" scope="col">Matched by</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="asset in current?.items" :key="asset.identity">
              <td v-if="result.target !== 'database'">{{ asset.catalog ?? '—' }}</td>
              <td
                v-if="
                  result.target === 'schema' ||
                  result.target === 'database' ||
                  result.target === 'table'
                "
              >
                {{ asset.namespace ?? '—' }}
              </td>
              <td v-if="result.target === 'table'">{{ asset.name }}</td>
              <td v-if="tab === 'excluded'">
                {{ asset.matched_by
                }}<small>{{ asset.inherited ? 'Inherited from parent' : 'Direct match' }}</small>
              </td>
            </tr>
            <tr v-if="!current?.items.length">
              <td colspan="4">No {{ tab }} assets in the known metadata.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <template #footer>
      <p>
        {{
          current
            ? `Showing ${current.known_count > 25 ? 'first ' : ''}${current.items.length} of ${current.count ?? current.known_count} ${tab} ${result?.complete ? 'assets' : 'known assets'}`
            : 'Read-only preview · No changes are saved'
        }}
      </p>
      <button class="button button-secondary" type="button" @click="emit('close')">Close</button>
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
/* Keep results scrollable while the modal heading, result tabs and Close action remain visible. */
.filter-preview[open] {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.filter-preview :deep(.tag-dialog__heading),
.filter-preview :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.filter-preview :deep(.tag-dialog__body) {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  gap: var(--space-3);
}
.filter-preview :deep(.tag-dialog__footer) {
  justify-content: space-between;
}
.filter-preview :deep(.tag-dialog__footer) p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.filter-preview-context {
  margin: 0;
  font-size: var(--font-size-small);
  color: var(--fg-secondary);
}
.filter-preview-notice {
  margin: 0;
  padding: var(--space-3);
  background: var(--status-warning-bg);
  color: var(--fg-primary);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
}
.filter-preview-results {
  min-height: 0;
  max-height: min(calc(var(--space-10) * 5), 40dvh);
  flex: 1 1 auto;
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
}
.filter-preview-results table {
  width: 100%;
  min-width: var(--tag-table-width);
  border-collapse: collapse;
  font-size: var(--font-size-small);
}
.filter-preview-results thead {
  position: sticky;
  top: 0;
  background: var(--bg-subtle);
  z-index: 1;
}
.filter-preview-results :is(th, td) {
  padding: var(--space-1) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: start;
  white-space: nowrap;
}
.filter-preview-results td small {
  display: inline;
  margin-inline-start: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>
