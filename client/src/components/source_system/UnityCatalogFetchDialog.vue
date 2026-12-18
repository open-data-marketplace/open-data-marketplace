<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { CircleAlert, LoaderCircle, RefreshCw } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

const props = defineProps<{ state: 'loading' | 'error' | 'partial' | 'timeout' }>();
const emit = defineEmits<{ close: []; retry: [] }>();
const retry = ref<HTMLButtonElement>();
const heading = ref<HTMLHeadingElement>();
const title = computed(() =>
  props.state === 'loading'
    ? 'Fetching catalogs...'
    : props.state === 'partial'
      ? 'Catalog discovery incomplete'
      : props.state === 'timeout'
        ? 'Fetching catalogs is taking too long'
        : "Couldn't fetch catalogs",
);
watch(
  () => props.state,
  async (state) => {
    await nextTick();
    if (state === 'loading') heading.value?.focus();
    else retry.value?.focus();
  },
  { immediate: true },
);
</script>
<template>
  <MarketplaceDialog
    class="catalog-fetch-dialog"
    :class="{ 'catalog-fetch-dialog--loading': state === 'loading' }"
    :title="title"
    :busy="state === 'loading'"
    hide-close-button
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div
        class="catalog-fetch-dialog__content"
        :role="state === 'loading' ? 'status' : 'alert'"
        aria-atomic="true"
      >
        <LoaderCircle
          v-if="state === 'loading'"
          class="catalog-fetch-dialog__icon catalog-fetch-dialog__spinner"
          aria-hidden="true"
        />
        <CircleAlert v-else class="catalog-fetch-dialog__icon" aria-hidden="true" />
        <div>
          <h2 :id="titleId" ref="heading" tabindex="-1">{{ title }}</h2>
          <p v-if="state === 'loading'">
            Retrieving catalogs from Unity Catalog.<br />This may take a few seconds.
          </p>
          <template v-else>
            <p v-if="state === 'partial'">
              Only part of the catalog inventory was retrieved. Retry fetching to prepare the
              complete inventory.
            </p>
            <p v-else-if="state === 'timeout'">
              Unity Catalog hasn't responded yet. You can retry the request.
            </p>
            <p v-else>Unable to retrieve catalogs from Unity Catalog. You can retry the request.</p>
            <p class="catalog-fetch-dialog__reassurance">Your settings and rules are safe.</p>
          </template>
        </div>
      </div>
    </template>
    <template #footer>
      <p v-if="state === 'loading'" class="catalog-fetch-dialog__automatic">
        This window will close automatically.
      </p>
      <template v-else>
        <button type="button" class="button button-secondary" @click="emit('close')">Close</button>
        <button ref="retry" type="button" class="button button-primary" @click="emit('retry')">
          <RefreshCw :size="16" aria-hidden="true" /> Retry fetching
        </button>
      </template>
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
.catalog-fetch-dialog {
  max-width: calc(var(--tag-dialog-width) - var(--space-6));
  box-shadow: var(--shadow-xs);
}
.catalog-fetch-dialog--loading {
  max-width: calc(var(--tag-dialog-width) - var(--space-9));
}
.catalog-fetch-dialog__content {
  display: flex;
  align-items: flex-start;
  gap: var(--space-5);
}
.catalog-fetch-dialog__icon {
  flex: none;
  width: var(--space-7);
  height: var(--space-7);
  color: var(--action-bg);
}
.catalog-fetch-dialog__content h2 {
  font-size: var(--font-size-body);
  line-height: var(--line-height-heading);
}
.catalog-fetch-dialog .catalog-fetch-dialog__content p {
  margin: var(--space-2) 0 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.catalog-fetch-dialog__reassurance,
.catalog-fetch-dialog__automatic {
  font-size: var(--font-size-caption);
}
.catalog-fetch-dialog__automatic {
  width: 100%;
  margin: 0;
  text-align: center;
}
.catalog-fetch-dialog :deep(.tag-dialog__body) {
  display: none;
}
.catalog-fetch-dialog__spinner {
  animation: catalog-fetch-spin 1s linear infinite;
}
@keyframes catalog-fetch-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .catalog-fetch-dialog__spinner {
    animation: none;
  }
}
</style>
