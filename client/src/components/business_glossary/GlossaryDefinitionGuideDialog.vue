<script setup lang="ts">
import { CircleCheck, CircleX, FileText, Info, Layers, Target, UsersRound } from '@lucide/vue';
import VocabularyGuideDialog from './VocabularyGuideDialog.vue';

const emit = defineEmits<{ close: [] }>();
const guidelines = [
  {
    id: 'language',
    title: 'Use business language',
    description: 'Write for a broad business audience. Avoid technical or system-specific terms.',
    icon: UsersRound,
  },
  {
    id: 'clarity',
    title: 'Be clear and concise',
    description: 'Focus on the essential meaning. Keep the definition short and to the point.',
    icon: Target,
  },
  {
    id: 'scope',
    title: 'Explain the scope',
    description: 'Clarify what is included and, when relevant, what is excluded.',
    icon: Layers,
  },
  {
    id: 'context',
    title: 'Add context where helpful',
    description: 'Consider adding examples, synonyms or related terms to improve understanding.',
    icon: FileText,
  },
];
const examples = [
  {
    id: 'bad',
    title: 'Too technical',
    icon: CircleX,
    definition:
      'A party record in the CRM system representing an individual or legal entity with an active policy.',
    explanation:
      'This definition uses technical or system-specific language and does not clearly explain the business meaning.',
  },
  {
    id: 'good',
    title: 'Clear and effective',
    icon: CircleCheck,
    definition:
      'A person or organisation that has, or may have, a contractual relationship with the organization to receive products or services.',
    characteristics: [
      'Uses clear business language',
      'Explains the meaning in a concise way',
      'Applicable across the organisation',
    ],
  },
];
</script>

<template>
  <VocabularyGuideDialog
    class="definition-guide-dialog"
    title="Write clear definitions"
    subtitle="Explain the meaning, scope and context in simple business language"
    :icon="FileText"
    tone="success"
    wide
    @close="emit('close')"
  >
    <div class="definition-guide-layout">
      <div class="definition-guide-explanation">
        <section>
          <h3>Why clear definitions matter</h3>
          <p>
            A clear definition ensures that everyone understands what a term means. It reduces
            ambiguity, supports consistent use across the organization and makes it easier to find,
            apply and reuse business terms in the right context.
          </p>
        </section>
        <section>
          <h3>Guidelines for good definitions</h3>
          <ul class="definition-guidelines">
            <li v-for="guideline in guidelines" :key="guideline.id" class="definition-guideline">
              <span
                class="definition-guideline__icon"
                :class="`definition-guideline__icon--${guideline.id}`"
                aria-hidden="true"
              >
                <component :is="guideline.icon" />
              </span>
              <div>
                <h4>{{ guideline.title }}</h4>
                <p>{{ guideline.description }}</p>
              </div>
            </li>
          </ul>
        </section>
      </div>
      <section class="definition-example" aria-label="Illustrative Customer definition examples">
        <h3>Example</h3>
        <section
          v-for="example in examples"
          :key="example.id"
          class="definition-example__case"
          :class="`definition-example__case--${example.id}`"
        >
          <h4>
            <component :is="example.icon" aria-hidden="true" />
            {{ example.title }}
          </h4>
          <dl class="definition-example__content">
            <div>
              <dt>Business term</dt>
              <dd class="definition-example__term">Customer</dd>
            </div>
            <div>
              <dt>Definition</dt>
              <dd class="definition-example__definition">{{ example.definition }}</dd>
            </div>
          </dl>
          <p v-if="example.explanation" class="definition-example__explanation">
            {{ example.explanation }}
          </p>
          <ul v-if="example.characteristics" class="definition-example__checks">
            <li v-for="characteristic in example.characteristics" :key="characteristic">
              <CircleCheck aria-hidden="true" />{{ characteristic }}
            </li>
          </ul>
        </section>
      </section>
    </div>
    <aside class="definition-guide-tip">
      <Info aria-hidden="true" />
      <div>
        <h3>Tip</h3>
        <p>
          A good definition answers: What is it? What is included? And, when relevant, what is
          excluded?
        </p>
      </div>
    </aside>
  </VocabularyGuideDialog>
</template>

<style scoped>
.definition-guide-layout {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: var(--space-4);
}
.definition-guide-explanation {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}
.definition-guide-dialog h3,
.definition-guide-dialog h4 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.definition-guide-dialog h4 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
.definition-guide-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.definition-guidelines {
  display: grid;
  gap: var(--space-3);
  padding: 0;
  margin: 0;
  list-style: none;
}
.definition-guideline {
  display: grid;
  grid-template-columns: var(--feature-icon-size) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.definition-guideline__icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.definition-guideline__icon--clarity {
  background: var(--entity-glossary-background);
  color: var(--entity-glossary-color);
}
.definition-guideline__icon--scope {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.definition-guideline__icon--context {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.definition-guideline__icon svg,
.definition-guide-tip > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.definition-example {
  min-width: 0;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.definition-example__case {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
}
.definition-example__case + .definition-example__case {
  margin-top: var(--space-2);
}
.definition-example__case--bad {
  background: color-mix(in srgb, var(--status-danger-bg) 55%, var(--bg-surface));
}
.definition-example__case--good {
  background: var(--status-success-bg);
}
.definition-example__case h4 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.definition-example__case h4 svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.definition-example__case--bad h4 svg {
  color: var(--status-danger);
}
.definition-example__case--good h4 svg {
  color: var(--status-success);
}
.definition-example__content {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-1);
  margin: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.definition-example__content dt {
  margin-bottom: var(--space-1);
  color: var(--fg-heading);
  font-weight: var(--font-weight-card-title);
}
.definition-example__content dd {
  margin: 0;
  border-radius: var(--radius-sm);
}
.definition-example__term {
  padding-inline: var(--space-1);
  background: var(--status-info-bg);
  color: var(--fg-heading);
  font-weight: var(--font-weight-card-title);
}
.definition-example__definition {
  padding: var(--space-1);
  background: var(--bg-subtle);
}
.definition-example__checks {
  display: grid;
  gap: var(--space-1);
  padding: 0;
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
  list-style: none;
}
.definition-example__checks li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-1);
}
.definition-example__checks svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
  color: var(--status-success);
}
.definition-guide-dialog .definition-example__explanation {
  margin-top: var(--space-1);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.definition-guide-tip {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.definition-guide-tip > div {
  flex: 1;
  min-width: 0;
}
.definition-guide-tip h3 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-caption);
}
@media (max-width: 800px) {
  .definition-guide-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-5);
  }
}
@media (max-width: 600px) {
  .definition-guideline {
    grid-template-columns: var(--space-7) minmax(0, 1fr);
  }
  .definition-guideline__icon {
    width: var(--space-7);
    height: var(--space-7);
  }
}
</style>
