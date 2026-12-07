<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ChevronRight } from '@lucide/vue';

const emit = defineEmits<{ fitChange: [fits: boolean] }>();
const card = ref<HTMLElement | null>(null);
let observer: ResizeObserver | undefined;

function updateFit() {
  // Pin guidance only when every principle can fit below the shared application header.
  if (!card.value) return;
  const tokens = getComputedStyle(document.documentElement);
  const header = Number.parseFloat(tokens.getPropertyValue('--app-header-height'));
  const gutter = Number.parseFloat(tokens.getPropertyValue('--space-4'));
  emit(
    'fitChange',
    card.value.getBoundingClientRect().height + header + gutter * 2 <= window.innerHeight,
  );
}
onMounted(() => {
  // Recheck after disclosure, font or viewport changes without storing a visitor preference.
  updateFit();
  if (card.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(updateFit);
    observer.observe(card.value);
  }
  window.addEventListener('resize', updateFit);
});
onBeforeUnmount(() => {
  // Leaving creation releases the guidance-only layout listeners.
  observer?.disconnect();
  window.removeEventListener('resize', updateFit);
});
</script>

<template>
  <section ref="card" class="data-product-guide" aria-labelledby="data-product-guide-title">
    <h2 id="data-product-guide-title">Design guidance</h2>
    <ul class="data-product-guide__principles" role="list">
      <li><strong>Define a clear business purpose.</strong> State the subject, value and scope.</li>
      <li><strong>Design for reuse.</strong> Consider several consumers and use cases.</li>
      <li><strong>Use familiar terminology.</strong> Choose names and definitions people know.</li>
      <li>
        <strong>Build trust.</strong> Show ownership, definitions, lineage, data quality, security
        and limitations.
      </li>
    </ul>

    <!-- Keep the detailed principles available without interrupting form entry. -->
    <details class="data-product-guide__more">
      <summary><ChevronRight aria-hidden="true" />More design guidance</summary>
      <ul class="data-product-guide__principles" role="list">
        <li><strong>Focus.</strong> Group data around one business subject.</li>
        <li>
          <strong>Ease of use.</strong> Use clear structures, stable IDs and simple relationships.
        </li>
        <li><strong>Detail and history.</strong> Preserve what future uses may need.</li>
        <li>
          <strong>Stability.</strong> Shield consumers from source changes and manage breaking
          changes.
        </li>
        <li>
          <strong>Product type.</strong> Choose Source-aligned, Subject-oriented or
          Consumer-aligned.
        </li>
        <li><strong>Product mindset.</strong> Design for the people who will use the data.</li>
      </ul>
    </details>
  </section>
</template>

<style scoped>
.data-product-guide {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.data-product-guide h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
}
.data-product-guide__principles {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-3) 0 0;
  padding-inline-start: var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.data-product-guide__principles strong {
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
}
.data-product-guide__more {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.data-product-guide__more summary {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: fit-content;
  min-height: var(--space-5);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  cursor: pointer;
}
.data-product-guide__more summary::-webkit-details-marker {
  display: none;
}
.data-product-guide__more summary:hover {
  text-decoration: underline;
}
.data-product-guide__more summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.data-product-guide__more summary svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.data-product-guide__more[open] summary svg {
  transform: rotate(90deg);
}
</style>
