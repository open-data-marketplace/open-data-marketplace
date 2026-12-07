<script setup lang="ts">
import { ref, useId } from 'vue';
import { ChevronRight, X } from '@lucide/vue';

defineProps<{
  title: string;
  sourceName: string;
  rows: { label: string; value: string }[];
  emptyMessage?: string;
}>();

// Each summary has its own accessible dialog and keeps focus on its trigger after dismissal.
const titleId = useId();
const dialog = ref<HTMLDialogElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);

function close() {
  // Native Escape and explicit dismissal share the same focus restoration.
  dialog.value?.close();
  trigger.value?.focus();
}
</script>

<template>
  <section class="settings-summary" :aria-labelledby="titleId">
    <h3 :id="titleId">
      <slot name="icon" />
      {{ title }}
    </h3>
    <p v-if="emptyMessage">{{ emptyMessage }}</p>
    <dl v-else class="summary-properties">
      <template v-for="row in rows" :key="row.label">
        <dt>{{ row.label }}</dt>
        <dd>{{ row.value }}</dd>
      </template>
    </dl>
    <div class="summary-action">
      <button
        ref="trigger"
        type="button"
        class="source-settings-text-button"
        aria-haspopup="dialog"
        :aria-label="`View details for ${title}`"
        @click="dialog?.showModal()"
      >
        View details <ChevronRight :size="16" aria-hidden="true" />
      </button>
    </div>

    <dialog
      ref="dialog"
      class="settings-drawer"
      :aria-labelledby="`${titleId}-details`"
      @cancel.prevent="close"
      @click.self="close"
    >
      <div class="drawer-panel">
        <header class="drawer-header">
          <div>
            <p>{{ sourceName }}</p>
            <h2 :id="`${titleId}-details`">{{ title }}</h2>
          </div>
          <button
            type="button"
            class="button button-secondary drawer-close"
            aria-label="Close details"
            autofocus
            @click="close"
          >
            <X :size="18" aria-hidden="true" />
          </button>
        </header>
        <div class="drawer-content">
          <slot />
        </div>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.settings-summary {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}

.settings-summary h3,
.settings-summary p,
.drawer-header h2 {
  margin: 0;
}

.settings-summary h3 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.summary-properties {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr);
  gap: var(--space-1) var(--space-3);
  margin: 0;
  overflow-wrap: anywhere;
}

.summary-properties dt,
.settings-summary p {
  color: var(--fg-secondary);
}

.summary-properties dd {
  margin: 0;
}

.summary-action {
  margin-top: auto;
  border-top: var(--border-width) solid var(--border-default);
}

.settings-drawer {
  position: fixed;
  inset: 0 0 0 auto;
  width: min(100%, 36rem);
  max-width: none;
  height: 100dvh;
  max-height: none;
  margin: 0;
  padding: 0;
  overflow: auto;
  border: 0;
  border-inline-start: var(--border-width) solid var(--border-default);
  border-radius: 0;
  background: var(--bg-surface);
  color: var(--fg-primary);
  overscroll-behavior: contain;
}

.drawer-panel {
  min-height: 100%;
}

.drawer-header {
  position: sticky;
  z-index: 1;
  top: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-5);
  border-bottom: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  overflow-wrap: anywhere;
}

.drawer-close {
  flex-shrink: 0;
}

.drawer-content {
  padding: var(--space-2) var(--space-5) var(--space-5);
}
</style>
