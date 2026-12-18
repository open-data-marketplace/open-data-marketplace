<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{
  offset: number;
  count: number;
  total: number;
  pageSize: number;
  singular: string;
  plural: string;
  loading: boolean;
  hideSinglePage?: boolean;
}>();
const emit = defineEmits<{ page: [page: number] }>();
const currentPage = computed(() => Math.floor(props.offset / props.pageSize) + 1);
const totalPages = computed(() => Math.ceil(props.total / props.pageSize));
const pageButtons = computed<Array<number | string>>(() => {
  const count = totalPages.value;
  const current = currentPage.value;
  if (count <= 7) return Array.from({ length: count }, (_, index) => index + 1);
  if (current <= 4) return [1, 2, 3, 4, 5, 'ellipsis-right', count];
  if (current >= count - 3)
    return [1, 'ellipsis-left', count - 4, count - 3, count - 2, count - 1, count];
  return [1, 'ellipsis-left', current - 1, current, current + 1, 'ellipsis-right', count];
});
</script>

<template>
  <footer class="metadata-pagination">
    <span aria-live="polite"
      >Showing {{ total ? offset + 1 : 0 }}–{{ offset + count }} of {{ total }}
      {{ total === 1 ? singular : plural }}</span
    >
    <nav
      v-if="!hideSinglePage || totalPages > 1"
      :aria-label="`${singular.charAt(0).toUpperCase() + singular.slice(1)} pages`"
    >
      <button
        type="button"
        :disabled="loading || currentPage === 1"
        @click="emit('page', currentPage - 1)"
      >
        Previous
      </button>
      <template v-for="(page, index) in pageButtons" :key="`${page}-${index}`">
        <span v-if="typeof page !== 'number'" aria-hidden="true">…</span>
        <button
          v-else
          class="metadata-page-number"
          :class="{ 'metadata-page-current': page === currentPage }"
          type="button"
          :aria-current="page === currentPage ? 'page' : undefined"
          :aria-label="`Page ${page}`"
          :disabled="loading"
          @click="emit('page', page)"
        >
          {{ page }}
        </button>
      </template>
      <button
        type="button"
        :disabled="loading || currentPage >= totalPages"
        @click="emit('page', currentPage + 1)"
      >
        Next
      </button>
    </nav>
  </footer>
</template>

<style scoped>
.metadata-pagination {
  display: flex;
  min-height: 64px;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-2) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.metadata-pagination nav {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.metadata-pagination button {
  display: inline-flex;
  min-width: 38px;
  min-height: 38px;
  align-items: center;
  justify-content: center;
  padding-inline: var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.metadata-pagination button:hover:not(:disabled) {
  border-color: var(--border-default);
  background: var(--bg-subtle);
}
.metadata-pagination .metadata-page-current {
  background: var(--bg-subtle);
  color: var(--brand-navigation-text);
}
.metadata-pagination .metadata-page-current:hover:not(:disabled) {
  background: var(--bg-hover);
}
.metadata-pagination button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.metadata-pagination button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.metadata-pagination nav > span {
  padding-inline: var(--space-1);
  color: var(--fg-muted);
}
@media (max-width: 700px) {
  .metadata-pagination {
    align-items: flex-start;
    flex-direction: column;
    padding-inline: 0;
  }
  .metadata-pagination nav {
    max-width: 100%;
    flex-wrap: wrap;
  }
}
</style>
