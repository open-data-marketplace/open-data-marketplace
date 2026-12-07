<script setup lang="ts">
import { ref, watch } from 'vue';
import type { LinkedTermAssetPage } from '../../services/generated/linked_term_asset_page';
import { listLinkedTermAssets } from '../../services/linkedTermAssets';
import RetryNotice from '../shared/RetryNotice.vue';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';

const props = defineProps<{ termId: number }>();
const pageSize = 10;
const offset = ref(0);
const retry = ref(0);
const page = ref<LinkedTermAssetPage>();
const loading = ref(true);
const error = ref(false);

// A pending page from another term must never replace this term's links.
watch(
  [() => props.termId, offset, retry],
  async ([termId, start], _previous, onCleanup) => {
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    loading.value = true;
    error.value = false;
    try {
      const result = await listLinkedTermAssets(termId, start, pageSize, controller.signal);
      if (controller.signal.aborted) return;
      if (start && start >= result.total) {
        offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
        return;
      }
      page.value = result;
    } catch {
      if (!controller.signal.aborted) error.value = true;
    } finally {
      if (!controller.signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);
</script>

<template>
  <section
    class="linked-term-assets"
    aria-labelledby="linked-term-assets-title"
    :aria-busy="loading"
  >
    <h2 id="linked-term-assets-title">
      Linked data assets
      <span v-if="page" class="linked-term-assets__count" aria-hidden="true">{{ page.total }}</span>
    </h2>
    <RetryNotice v-if="error" message="Linked data assets could not be loaded." @retry="retry++" />
    <p v-else-if="loading && !page" role="status">Loading linked data assets…</p>
    <p v-else-if="page && !page.total">No data assets linked yet.</p>
    <table v-else-if="page" role="table" aria-labelledby="linked-term-assets-title">
      <thead>
        <tr>
          <th scope="col">Data asset</th>
          <th scope="col">Asset type</th>
          <th scope="col">Qualified path</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        <tr v-for="asset in page.items" :key="asset.id" role="row">
          <td role="cell">
            <a :href="`#assets/${asset.id}`"
              ><AssetTypeIcon :code="asset.asset_type_code" />{{ asset.name }}</a
            >
          </td>
          <td role="cell">{{ asset.asset_type }}</td>
          <td class="linked-term-assets__path" role="cell">
            {{ asset.qualified_name || 'Not available' }}
          </td>
        </tr>
      </tbody>
    </table>
    <nav v-if="page && (page.total > pageSize || offset)" aria-label="Linked asset pages">
      <span role="status"
        >{{ offset + 1 }}–{{ Math.min(offset + pageSize, page.total) }} of {{ page.total }}</span
      >
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || !offset"
        @click="offset -= pageSize"
      >
        Previous
      </button>
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || offset + pageSize >= page.total"
        @click="offset += pageSize"
      >
        Next
      </button>
    </nav>
  </section>
</template>

<style scoped>
/* Match the overview cards while keeping physical metadata scannable at narrow widths. */
.linked-term-assets {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.linked-term-assets h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.linked-term-assets__count {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.linked-term-assets table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: var(--font-size-small);
}
.linked-term-assets :is(th, td) {
  padding: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: left;
  overflow-wrap: anywhere;
}
.linked-term-assets th:first-child {
  width: 34%;
}
.linked-term-assets th:nth-child(2) {
  width: 20%;
}
.linked-term-assets a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
  text-decoration: underline;
}
.linked-term-assets__path,
.linked-term-assets p,
.linked-term-assets nav span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.linked-term-assets p {
  margin: 0;
}
.linked-term-assets nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
@media (max-width: 600px) {
  /* Let long qualified paths use the full row while keeping table headers available to assistive technology. */
  .linked-term-assets :is(table, tbody) {
    display: block;
  }
  .linked-term-assets thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .linked-term-assets tbody tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    column-gap: var(--space-2);
    padding-block: var(--space-2);
    border-bottom: var(--border-width) solid var(--border-subtle);
  }
  .linked-term-assets td {
    padding: 0;
    border-bottom: 0;
  }
  .linked-term-assets__path {
    grid-column: 1 / -1;
    margin-top: var(--space-1);
  }
}
</style>
