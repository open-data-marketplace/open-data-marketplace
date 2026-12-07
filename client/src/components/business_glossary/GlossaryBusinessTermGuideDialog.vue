<script setup lang="ts">
import { FileText, Info, Lightbulb, PencilLine, Search, UsersRound } from '@lucide/vue';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import VocabularyGuideDialog from './VocabularyGuideDialog.vue';

const emit = defineEmits<{ close: [] }>();
const practices = [
  {
    id: 'check',
    title: 'Check before you create',
    description: 'Search existing glossaries to see whether the term already exists.',
    icon: Search,
  },
  {
    id: 'language',
    title: 'Use clear business language',
    description: 'Choose a name that is easy to understand and meaningful for the business.',
    icon: FileText,
  },
  {
    id: 'definition',
    title: 'Provide a concise definition',
    description: 'Explain the meaning, scope and context in simple business language.',
    icon: PencilLine,
  },
  {
    id: 'context',
    title: 'Add relevant context',
    description: 'Include examples, synonyms or related terms where helpful.',
    icon: UsersRound,
  },
];
</script>

<template>
  <VocabularyGuideDialog
    class="business-term-guide-dialog"
    title="Add business terms"
    subtitle="Define key business terminology for your glossary"
    :icon="ENTITY_VISUALS.business_term.component"
    tone="glossary"
    wide
    @close="emit('close')"
  >
    <div class="business-term-guide-layout">
      <div class="business-term-guide-explanation">
        <section>
          <h3>What is a business term?</h3>
          <p>
            A business term is a word or phrase used in the business that represents a concept,
            thing or idea. It provides a shared and commonly understood meaning, without going into
            technical or system-specific details.
          </p>
          <p>
            Business terms help people across the organization speak the same language and add
            context to data, processes, policies and other business concepts.
          </p>
        </section>
        <section>
          <h3>Good practices</h3>
          <ul class="business-term-practices">
            <li v-for="practice in practices" :key="practice.id" class="business-term-practice">
              <span
                class="business-term-practice__icon"
                :class="`business-term-practice__icon--${practice.id}`"
                aria-hidden="true"
              >
                <component :is="practice.icon" />
              </span>
              <div>
                <h4>{{ practice.title }}</h4>
                <p>{{ practice.description }}</p>
              </div>
            </li>
          </ul>
        </section>
      </div>
      <section class="business-term-example" aria-label="Example of a business term">
        <h3>Example</h3>
        <dl class="business-term-example__card">
          <div>
            <dt>Business term</dt>
            <dd class="business-term-example__term">Active Customer</dd>
          </div>
          <div>
            <dt>Definition</dt>
            <dd class="business-term-example__definition">
              A customer who currently has at least one active product or policy with the
              organization.
            </dd>
          </div>
          <div>
            <dt>Examples</dt>
            <dd>
              <ul>
                <li>A customer with an active insurance policy</li>
                <li>A customer with an active investment product</li>
              </ul>
            </dd>
          </div>
          <div>
            <dt>Related terms</dt>
            <dd class="business-term-example__chips">
              <MarketplaceStatusBadge
                v-for="term in ['Customer', 'Inactive Customer']"
                :key="term"
                :label="term"
                class="business-term-example__chip"
              />
            </dd>
          </div>
          <div>
            <dt>Used in</dt>
            <dd class="business-term-example__chips">
              <MarketplaceStatusBadge
                v-for="context in ['Customer Management', 'Reporting']"
                :key="context"
                :label="context"
                class="business-term-example__chip"
              />
            </dd>
          </div>
        </dl>
        <aside class="business-term-meaning">
          <Lightbulb aria-hidden="true" />
          <div>
            <h4>Focus on business meaning</h4>
            <p>
              Keep the definition business-oriented and avoid technical or system-specific details.
            </p>
          </div>
        </aside>
      </section>
    </div>
    <aside class="business-term-guide-info">
      <Info aria-hidden="true" />
      <div>
        <h3>A well-defined glossary creates a shared understanding</h3>
        <p>
          Consistent terminology helps people find, understand and use data and business concepts
          effectively across the organization.
        </p>
      </div>
    </aside>
  </VocabularyGuideDialog>
</template>

<style scoped>
.business-term-guide-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-4);
}
.business-term-guide-explanation {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}
.business-term-guide-dialog h3,
.business-term-guide-dialog h4 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.business-term-guide-dialog h4 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
.business-term-guide-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.business-term-guide-explanation section > p + p {
  margin-top: var(--space-2);
}
.business-term-practices {
  display: grid;
  gap: var(--space-3);
  padding: 0;
  margin: 0;
  list-style: none;
}
.business-term-practice {
  display: grid;
  grid-template-columns: var(--feature-icon-size) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.business-term-practice__icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.business-term-practice__icon--language {
  background: var(--guide-background);
  color: var(--guide-color);
}
.business-term-practice__icon--definition {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.business-term-practice__icon--context {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.business-term-practice__icon svg,
.business-term-meaning > svg,
.business-term-guide-info > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.business-term-example {
  min-width: 0;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.business-term-example__card {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-2);
  margin: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}
.business-term-example__card dt {
  margin-bottom: var(--space-1);
  color: var(--fg-heading);
  font-weight: var(--font-weight-card-title);
}
.business-term-example__card dd {
  margin: 0;
}
.business-term-example__card ul {
  padding-inline-start: var(--space-4);
  margin: 0;
}
.business-term-example__term,
.business-term-example__definition {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
}
.business-term-example__term {
  background: var(--status-info-bg);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-card-title);
}
.business-term-example__definition {
  background: var(--bg-subtle);
}
.business-term-example__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.business-term-example__chip {
  --status-neutral-bg: var(--bg-subtle);
}
.business-term-meaning,
.business-term-guide-info {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
}
.business-term-meaning {
  margin-top: var(--space-3);
  background: var(--status-success-bg);
  color: var(--status-success);
}
.business-term-meaning p {
  font-size: var(--font-size-badge);
}
.business-term-guide-info {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.business-term-guide-info > div {
  flex: 1;
  min-width: 0;
}
.business-term-guide-info h3 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
@media (max-width: 800px) {
  .business-term-guide-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-5);
  }
}
@media (max-width: 600px) {
  .business-term-practice {
    grid-template-columns: var(--space-7) minmax(0, 1fr);
  }
  .business-term-practice__icon {
    width: var(--space-7);
    height: var(--space-7);
  }
}
</style>
