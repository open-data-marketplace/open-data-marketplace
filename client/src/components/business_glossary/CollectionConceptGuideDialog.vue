<script setup lang="ts">
import { computed } from 'vue';
import { ArrowDown, Info } from '@lucide/vue';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import VocabularyGuideDialog from './VocabularyGuideDialog.vue';

const props = defineProps<{ kind: 'business_object' | 'business_attribute' }>();
const emit = defineEmits<{ close: [] }>();
const objectIcon = ENTITY_VISUALS.business_object.component;
const attributeIcon = ENTITY_VISUALS.business_attribute.component;
const attributes = ['Street Name', 'House Number', 'Postal Code', 'City', 'Country Code'];
const content = computed(() =>
  props.kind === 'business_object'
    ? {
        title: 'Add business objects',
        subtitle: 'Define the key business concepts in this domain',
        question: 'What is a business object?',
        definition:
          'A business object represents a business concept that has independent business meaning. It usually has multiple characteristics, can participate in relationships and can contain business attributes of its own.',
        examples: ['Customer', 'Customer Address', 'Product', 'Agreement', 'Claim', 'Employee'],
        callout: 'An object can be subordinate to another object.',
      }
    : {
        title: 'Add business attributes',
        subtitle: 'Describe the important characteristics of business objects',
        question: 'What is a business attribute?',
        definition:
          'A business attribute describes a specific characteristic of a business object. It is usually close to an atomic value, rather than a business concept with multiple characteristics of its own.',
        examples: [...attributes, 'Customer Type'],
        callout: 'An attribute describes one characteristic of an object.',
      },
);
</script>

<template>
  <VocabularyGuideDialog
    class="collection-concept-guide"
    :class="{ 'collection-concept-guide--attribute': kind === 'business_attribute' }"
    :title="content.title"
    :subtitle="content.subtitle"
    :icon="ENTITY_VISUALS[kind].component"
    :tone="kind === 'business_attribute' ? 'success' : 'info'"
    @close="emit('close')"
  >
    <div class="concept-guide-layout">
      <div class="concept-guide-explanation">
        <section>
          <h3>{{ content.question }}</h3>
          <p>{{ content.definition }}</p>
        </section>
        <section>
          <h3>Examples</h3>
          <ul class="concept-guide-examples">
            <li v-for="example in content.examples" :key="example">{{ example }}</li>
          </ul>
        </section>
        <aside class="concept-guide-callout">
          <Info aria-hidden="true" />
          <div>
            <p>{{ content.callout }}</p>
            <p v-if="kind === 'business_object'">
              For example, both <em>Customer</em> and <em>Customer Address</em> are business
              objects.
            </p>
            <p v-else>
              For example, <em>Street Name</em> and <em>Postal Code</em> are business attributes of
              <em>Customer Address</em>.
            </p>
          </div>
        </aside>
      </div>
      <!-- Both guides use composition: a subordinate Address is still an Object, not a kind of Customer. -->
      <section class="concept-guide-context" aria-label="Example in context">
        <h3>Example in context</h3>
        <ol class="concept-guide-tree">
          <li>
            <div class="concept-guide-node concept-guide-node--object">
              <component :is="objectIcon" aria-hidden="true" />
              <div><strong>Customer</strong><span>Business Object</span></div>
            </div>
            <div class="concept-guide-relationship">
              <ArrowDown aria-hidden="true" /><span>has</span>
            </div>
            <ol>
              <li>
                <div class="concept-guide-node concept-guide-node--object">
                  <component :is="objectIcon" aria-hidden="true" />
                  <div><strong>Customer Address</strong><span>Business Object</span></div>
                </div>
                <ul class="concept-guide-attributes" aria-label="Business Attributes">
                  <li v-for="attribute in attributes" :key="attribute">
                    <div class="concept-guide-node concept-guide-node--attribute">
                      <component :is="attributeIcon" aria-hidden="true" />
                      <strong>{{ attribute }}</strong>
                    </div>
                  </li>
                </ul>
              </li>
            </ol>
          </li>
        </ol>
      </section>
    </div>
  </VocabularyGuideDialog>
</template>

<style scoped>
.collection-concept-guide {
  --concept-color: var(--status-info);
}
.collection-concept-guide--attribute {
  --concept-color: var(--status-success);
}
.concept-guide-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  align-items: stretch;
  gap: var(--space-4);
}
.concept-guide-explanation {
  display: grid;
  align-content: start;
  gap: var(--space-4);
}
.concept-guide-layout h3 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.concept-guide-layout p,
.concept-guide-examples {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.concept-guide-examples {
  display: grid;
  gap: var(--space-1);
  padding-inline-start: var(--space-4);
}
.concept-guide-examples li::marker {
  color: var(--concept-color);
}
.concept-guide-callout {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.concept-guide-callout > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.concept-guide-callout p:first-child {
  margin-bottom: var(--space-1);
  color: var(--fg-heading);
}
.concept-guide-context {
  min-width: 0;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.concept-guide-context h3 {
  margin-bottom: var(--space-4);
}
.concept-guide-tree,
.concept-guide-tree ol,
.concept-guide-attributes {
  margin: 0;
  padding: 0;
  list-style: none;
}
.concept-guide-node {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.concept-guide-node--object {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.concept-guide-node--attribute {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.concept-guide-node svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.concept-guide-node strong {
  overflow-wrap: anywhere;
}
.concept-guide-node span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.concept-guide-relationship {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  padding-inline-start: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.concept-guide-relationship svg {
  width: var(--space-4);
  height: var(--space-5);
}
.concept-guide-attributes {
  margin-inline-start: var(--space-3);
}
.concept-guide-attributes > li {
  display: grid;
  grid-template-columns: var(--space-3) minmax(0, 1fr);
  padding-top: var(--space-2);
  border-inline-start: var(--border-width) solid var(--border-default);
}
.concept-guide-attributes > li::before {
  align-self: center;
  border-top: var(--border-width) solid var(--border-default);
  content: '';
}
@media (max-width: 600px) {
  .concept-guide-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
