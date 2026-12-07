<script setup lang="ts">
import {
  BookOpen,
  Check,
  FileText,
  Info,
  Quote,
  RefreshCw,
  Search,
  UsersRound,
  X,
} from '@lucide/vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import VocabularyGuideDialog from './VocabularyGuideDialog.vue';

const emit = defineEmits<{ close: [] }>();
const practices = [
  {
    title: 'Check before you create',
    description:
      'Search existing collections and glossaries to see whether the concept already exists.',
    icon: Search,
  },
  {
    title: 'Use clear and business-friendly names',
    description: 'Choose names that are understandable, specific and meaningful to the business.',
    icon: FileText,
  },
  {
    title: 'Provide a good definition',
    description: 'Explain the meaning, scope and context in simple business language.',
    icon: BookOpen,
  },
  {
    title: 'Reuse instead of duplicate',
    description: 'Reuse or reference existing terms, objects and attributes where possible.',
    icon: RefreshCw,
  },
];
</script>

<template>
  <VocabularyGuideDialog
    class="consistency-guide-dialog"
    title="Keep it consistent"
    subtitle="Use clear names and definitions, and check before adding new concepts"
    :icon="UsersRound"
    tone="consistency"
    wide
    @close="emit('close')"
  >
    <div class="consistency-guide-layout">
      <section class="consistency-guide-why">
        <h3>Why consistency matters</h3>
        <p>
          Consistent names, definitions and reuse of existing concepts help create a shared
          understanding across the organization. This reduces duplication, improves data quality and
          makes it easier to find and use the right business concepts.
        </p>
      </section>
      <aside class="consistency-guide-quote">
        <Quote aria-hidden="true" />
        <p>
          A consistent business vocabulary helps people speak the same language, make better
          decisions and work together more effectively.
        </p>
      </aside>
      <section class="consistency-guide-practices">
        <h3>Good practices</h3>
        <ul>
          <li v-for="practice in practices" :key="practice.title" class="consistency-practice">
            <span class="consistency-practice__icon" aria-hidden="true">
              <component :is="practice.icon" />
            </span>
            <div>
              <h4>{{ practice.title }}</h4>
              <p>{{ practice.description }}</p>
            </div>
          </li>
        </ul>
      </section>
      <section class="consistency-guide-example">
        <h3>Example</h3>
        <section class="consistency-example-section">
          <h4>
            <span class="consistency-example-status consistency-example-status--bad"
              ><X aria-hidden="true" /></span
            >Avoid duplicates
          </h4>
          <div
            class="consistency-example-record"
            v-for="location in ['Sales', 'Marketing']"
            :key="location"
          >
            <div>
              <strong>Customer</strong><span>Collection: {{ location }}</span>
            </div>
          </div>
          <p class="consistency-example-message consistency-example-message--bad">
            The same concept should not be created independently in multiple collections or
            glossaries.
          </p>
        </section>
        <section class="consistency-example-section">
          <h4>
            <span class="consistency-example-status consistency-example-status--good"
              ><Check aria-hidden="true" /></span
            >Better: reuse and reference
          </h4>
          <div class="consistency-example-record">
            <div><strong>Customer</strong><span>Collection: Sales</span></div>
            <MarketplaceStatusBadge label="Reused" tone="success" />
          </div>
          <p class="consistency-example-message consistency-example-message--good">
            Use the existing concept and reference it from another collection or glossary.
          </p>
        </section>
      </section>
    </div>
    <aside class="consistency-guide-info">
      <Info aria-hidden="true" />
      <div>
        <h3>Need more guidance?</h3>
        <p>Follow the naming and modelling guidelines for examples and best practices.</p>
      </div>
    </aside>
  </VocabularyGuideDialog>
</template>

<style scoped>
.consistency-guide-layout {
  display: grid;
  grid-template-areas: 'why quote' 'practices example';
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.consistency-guide-layout > * {
  min-width: 0;
}
.consistency-guide-why {
  grid-area: why;
}
.consistency-guide-quote {
  display: flex;
  grid-area: quote;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--guide-background);
  color: var(--guide-color);
}
.consistency-guide-practices {
  grid-area: practices;
}
.consistency-guide-example {
  grid-area: example;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.consistency-guide-dialog h3,
.consistency-guide-dialog h4 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.consistency-guide-dialog h4 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
.consistency-guide-why h3,
.consistency-guide-example h3 {
  margin-bottom: var(--space-1);
}
.consistency-guide-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.consistency-guide-quote p {
  color: var(--fg-primary);
}
.consistency-guide-practices ul {
  display: grid;
  gap: var(--space-4);
  padding: 0;
  margin: 0;
  list-style: none;
}
.consistency-practice {
  display: grid;
  grid-template-columns: var(--feature-icon-size) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.consistency-practice__icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.consistency-practice__icon svg,
.consistency-guide-quote > svg,
.consistency-guide-info > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.consistency-example-section + .consistency-example-section {
  padding-top: var(--space-2);
  margin-top: var(--space-2);
  border-top: var(--border-width) solid var(--border-default);
}
.consistency-example-section h4 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
}
.consistency-example-status {
  display: grid;
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
  place-items: center;
  border-radius: var(--radius-pill);
}
.consistency-example-status svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.consistency-example-status--bad,
.consistency-guide-dialog .consistency-example-message--bad {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.consistency-example-status--good,
.consistency-guide-dialog .consistency-example-message--good {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.consistency-guide-dialog .consistency-example-message--bad {
  background: color-mix(in srgb, var(--status-danger-bg) 55%, var(--bg-surface));
}
.consistency-example-record {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.consistency-example-record + .consistency-example-record {
  margin-top: var(--space-1);
}
.consistency-example-record strong,
.consistency-example-record span:not(.marketplace-status-badge) {
  display: block;
}
.consistency-example-record span:not(.marketplace-status-badge) {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.consistency-guide-dialog .consistency-example-message {
  padding: var(--space-1) var(--space-2);
  margin-top: var(--space-1);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.consistency-guide-info {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.consistency-guide-info div {
  flex: 1;
  min-width: 0;
}
.consistency-guide-info h3 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
@media (max-width: 800px) {
  .consistency-guide-layout {
    grid-template-areas: 'why' 'quote' 'practices' 'example';
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-5);
  }
}
@media (max-width: 600px) {
  .consistency-practice {
    grid-template-columns: var(--space-7) minmax(0, 1fr);
  }
  .consistency-practice__icon {
    width: var(--space-7);
    height: var(--space-7);
  }
}
</style>
