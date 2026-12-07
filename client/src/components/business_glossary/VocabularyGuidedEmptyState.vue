<script setup lang="ts">
import { computed, ref, useId, type Component } from 'vue';
import { BookOpen, Network, PencilLine, UsersRound } from '@lucide/vue';
import { branding } from '../../services/branding';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import CollectionConceptGuideDialog from './CollectionConceptGuideDialog.vue';
import RelationshipGuideDialog from './RelationshipGuideDialog.vue';
import ConsistencyGuideDialog from './ConsistencyGuideDialog.vue';
import GlossaryBusinessTermGuideDialog from './GlossaryBusinessTermGuideDialog.vue';
import GlossaryDefinitionGuideDialog from './GlossaryDefinitionGuideDialog.vue';
import { starterRelationshipTypes } from '../../services/generated/starter_relationship_types';

type Guide =
  | 'business_object'
  | 'business_attribute'
  | 'business_term'
  | 'glossary_definitions'
  | 'relationships'
  | 'consistency';
interface GuideStep {
  title: string;
  icon: Component;
  body: string;
  examples?: string[];
  ending?: string;
  guide?: Guide;
}
const guideLabels: Record<Guide, string> = {
  business_object: 'Learn more about adding business objects',
  business_attribute: 'Learn more about adding business attributes',
  business_term: 'Learn more about adding business terms',
  glossary_definitions: 'Learn more about writing clear business definitions',
  relationships: 'Learn more about linking with relationships',
  consistency: 'Learn more about keeping business concepts consistent',
};
const relationshipStep: GuideStep = {
  title: 'Link with relationships',
  icon: Network,
  body: 'Use relationship types like ',
  examples: Object.values(starterRelationshipTypes).map((type) => type.label),
  ending: ' to connect business concepts.',
  guide: 'relationships',
};

const props = defineProps<{ collectionContext?: boolean; titleId?: string }>();
const id = useId();
const titleId = computed(() => props.titleId ?? `${id}-title`);
const activeGuide = ref<Guide | null>(null);
function openGuide(kind: Guide, event: MouseEvent) {
  // Capture the exact tile for focus restoration, including browsers that do not focus mouse-clicked buttons.
  if (event.currentTarget instanceof HTMLElement) event.currentTarget.focus();
  activeGuide.value = kind;
}
const noun = computed(() => (props.collectionContext ? 'collection' : 'glossary'));
const steps = computed<GuideStep[]>(() =>
  props.collectionContext
    ? [
        {
          title: 'Add business objects',
          icon: ENTITY_VISUALS.business_object.component,
          body: 'Start with the key business objects in this domain, for example ',
          examples: ['Customer', 'Customer Address'],
          ending: '.',
          guide: 'business_object',
        },
        {
          title: 'Add business attributes',
          icon: ENTITY_VISUALS.business_attribute.component,
          body: 'Add the important attributes for each object, such as ',
          examples: ['Street Name', 'Postal Code', 'Customer Type'],
          ending: '.',
          guide: 'business_attribute',
        },
        relationshipStep,
        {
          title: 'Keep it consistent',
          icon: UsersRound,
          body: 'Use clear names and definitions, and check existing collections before adding new terms.',
          guide: 'consistency',
        },
      ]
    : [
        {
          title: 'Add business terms',
          icon: ENTITY_VISUALS.business_term.component,
          body: 'Start with important terminology used by the business, for example ',
          examples: ['Customer', 'Active Customer', 'Customer Segment'],
          ending: '.',
          guide: 'business_term',
        },
        {
          title: 'Write clear definitions',
          icon: PencilLine,
          body: 'Describe what each term means in business language and avoid technical or system-specific definitions.',
          guide: 'glossary_definitions',
        },
        relationshipStep,
        {
          title: 'Keep it consistent',
          icon: UsersRound,
          body: 'Check existing glossaries before creating a term and reuse established terminology where appropriate.',
          guide: 'consistency',
        },
      ],
);
</script>

<template>
  <section class="guided-empty-state" :aria-labelledby="titleId">
    <div class="guided-empty-state__intro">
      <div>
        <p class="guided-empty-state__eyebrow">Get started</p>
        <h2 :id="titleId" tabindex="-1">This {{ noun }} is empty</h2>
        <template v-if="collectionContext">
          <p>Add business objects and attributes to describe the key concepts in this domain.</p>
          <p>
            Use this collection to capture business meaning, define relationships and make data
            understandable and reusable across {{ branding.organization_short_name }}.
          </p>
        </template>
        <template v-else>
          <p>Add business terms to establish a shared vocabulary for this domain.</p>
          <p>
            Use this glossary to define important business language, clarify meaning and help people
            use consistent terminology across {{ branding.organization_short_name }}.
          </p>
        </template>
        <div class="guided-empty-state__actions"><slot name="actions" /></div>
      </div>
      <svg
        class="guided-empty-state__illustration"
        viewBox="0 0 440 250"
        aria-hidden="true"
        focusable="false"
      >
        <path
          class="vocabulary-art__wash"
          d="M37 226C-1 178 59 147 75 106S154 9 216 27s64 62 111 59 107 45 93 98-92 45-146 45Z"
        />
        <rect class="vocabulary-art__window" x="125" y="46" width="247" height="180" rx="8" />
        <path
          class="vocabulary-art__chrome"
          d="M133 46h231a8 8 0 0 1 8 8v14H125V54a8 8 0 0 1 8-8Z"
        />
        <g class="vocabulary-art__dots">
          <circle cx="137" cy="57" r="2" />
          <circle cx="145" cy="57" r="2" />
          <circle cx="153" cy="57" r="2" />
        </g>
        <g class="vocabulary-art__concept">
          <rect x="142" y="83" width="213" height="57" rx="6" />
          <rect x="142" y="154" width="213" height="57" rx="6" />
        </g>
        <path class="vocabulary-art__connection" d="M247 140v14m-5-5 5 5 5-5" />
        <g class="vocabulary-art__icon">
          <path
            v-if="collectionContext"
            d="m156 102 11-6 11 6v14l-11 6-11-6Zm0 0 11 6 11-6m-11 6v14m-11 45v16m6-16h16m-16 8h16m-16 8h16"
          />
          <path
            v-else
            d="M156 98q6-3 11 0 6-3 11 0v21q-5-3-11 0-5-3-11 0Zm11 0v21m-10 48h20m-20 8h20m-20 8h14"
          />
        </g>
        <g class="vocabulary-art__label">
          <text x="192" y="105">{{ collectionContext ? 'Business object' : 'Business term' }}</text>
          <text x="192" y="176">
            {{ collectionContext ? 'Business attribute' : 'Clear definition' }}
          </text>
        </g>
        <g class="vocabulary-art__lines">
          <rect x="192" y="115" width="139" height="5" rx="2" />
          <rect x="192" y="125" width="93" height="4" rx="2" />
          <rect x="192" y="186" width="139" height="5" rx="2" />
          <rect x="192" y="196" width="93" height="4" rx="2" />
        </g>
        <path class="vocabulary-art__person" d="m87 150-10 74h9l15-48 5 48h9l-3-74Z" />
        <path class="vocabulary-art__shirt" d="m87 112-11 37 37 7 3-32 19-17-4-6-27 21-1-12Z" />
        <circle class="vocabulary-art__skin" cx="98" cy="100" r="12" />
        <path
          class="vocabulary-art__person"
          d="M109 96c0-22-29-14-26 1 3 12-11 12-7 22 5 13 27 3 22-11-4-11 8-5 11-12Z"
        />
        <path
          class="vocabulary-art__plant"
          d="M399 209c-29-8-35-27-33-36 19 2 28 17 33 36m0-16c-20-19-20-42-9-53 13 15 13 32 9 53m1 14c2-29 17-44 30-45-1 20-9 37-30 45"
        />
        <path class="vocabulary-art__connection" d="M399 160v61" />
        <path class="vocabulary-art__chrome" d="m386 213 4 22h19l4-22Z" />
        <path class="vocabulary-art__ground" d="M53 236h375" />
      </svg>
    </div>
    <section class="guided-empty-state__guide" :aria-labelledby="`${id}-steps`">
      <p class="guided-empty-state__eyebrow">A short guide</p>
      <h3 :id="`${id}-steps`">How to use this {{ noun }}</h3>
      <p>
        {{
          collectionContext
            ? 'Follow these steps to build a clear and consistent view of your business concepts.'
            : 'Follow these steps to build a clear and consistent business vocabulary.'
        }}
      </p>
      <ol class="guided-empty-state__steps">
        <li
          v-for="(step, index) in steps"
          :key="step.title"
          class="guide-step"
          :class="{
            'guide-step--interactive': !!step.guide,
            'guide-step--selected': activeGuide === step.guide,
            'guide-step--business-term': step.guide === 'business_term',
          }"
        >
          <div class="guide-step__top">
            <span class="guide-step__number">{{ index + 1 }}</span>
            <component :is="step.icon" class="guide-step__icon" aria-hidden="true" />
          </div>
          <h4>{{ step.title }}</h4>
          <p :id="`${id}-step-${index}`">
            {{ step.body
            }}<template v-for="(example, i) in step.examples" :key="example"
              ><template v-if="i">{{ i + 1 === step.examples?.length ? ' or ' : ', ' }}</template
              ><em>{{ example }}</em></template
            >{{ step.ending }}
          </p>
          <button
            v-if="step.guide"
            class="guide-step__trigger"
            type="button"
            :aria-label="guideLabels[step.guide]"
            :aria-describedby="`${id}-step-${index}`"
            aria-haspopup="dialog"
            :aria-expanded="activeGuide === step.guide"
            @click="step.guide && openGuide(step.guide, $event)"
          />
        </li>
      </ol>
    </section>
    <aside class="guided-empty-state__help" :aria-labelledby="`${id}-help`">
      <BookOpen class="guided-empty-state__book" aria-hidden="true" />
      <div>
        <h4 :id="`${id}-help`">Need more guidance?</h4>
        <p>
          Select the tiles above for more information about the different aspects of building a
          {{ noun }}.
        </p>
      </div>
    </aside>
    <CollectionConceptGuideDialog
      v-if="
        collectionContext &&
        (activeGuide === 'business_object' || activeGuide === 'business_attribute')
      "
      :kind="activeGuide"
      @close="activeGuide = null"
    />
    <RelationshipGuideDialog v-if="activeGuide === 'relationships'" @close="activeGuide = null" />
    <ConsistencyGuideDialog v-if="activeGuide === 'consistency'" @close="activeGuide = null" />
    <GlossaryBusinessTermGuideDialog
      v-if="!collectionContext && activeGuide === 'business_term'"
      @close="activeGuide = null"
    />
    <GlossaryDefinitionGuideDialog
      v-if="!collectionContext && activeGuide === 'glossary_definitions'"
      @close="activeGuide = null"
    />
  </section>
</template>

<style scoped>
.guided-empty-state {
  min-width: 0;
  color: var(--fg-primary);
}
.guided-empty-state p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.guided-empty-state .guided-empty-state__eyebrow {
  margin-bottom: var(--space-2);
  color: var(--status-info);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-card-title);
  text-transform: uppercase;
}
.guided-empty-state h2,
.guided-empty-state h3,
.guided-empty-state h4 {
  margin: 0 0 var(--space-2);
  color: var(--fg-primary);
  line-height: var(--line-height-heading);
}
.guided-empty-state h2 {
  font-size: var(--font-size-page-heading);
}
.guided-empty-state h3 {
  font-size: var(--font-size-section-heading);
}
.guided-empty-state h4 {
  font-size: var(--font-size-small);
}
.guided-empty-state__intro {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-5);
}
.guided-empty-state__actions {
  margin-top: var(--space-5);
}
.guided-empty-state__illustration {
  width: 100%;
  height: auto;
  max-height: calc(var(--space-10) * 3);
}
.vocabulary-art__wash,
.vocabulary-art__concept {
  fill: var(--bg-subtle);
}
.vocabulary-art__window {
  fill: var(--bg-surface);
  stroke: var(--border-default);
}
.vocabulary-art__concept {
  stroke: var(--border-default);
}
.vocabulary-art__chrome,
.vocabulary-art__person {
  fill: var(--fg-secondary);
}
.vocabulary-art__dots {
  fill: var(--bg-surface);
}
.vocabulary-art__icon,
.vocabulary-art__connection,
.vocabulary-art__ground {
  fill: none;
  stroke: var(--fg-secondary);
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.vocabulary-art__icon {
  stroke: var(--link-color);
}
.vocabulary-art__label {
  fill: var(--fg-primary);
  font-family: inherit;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-card-title);
}
.vocabulary-art__lines {
  fill: var(--border-default);
}
.vocabulary-art__shirt {
  fill: var(--entity-data-product-color);
}
.vocabulary-art__skin {
  fill: var(--status-warning-bg);
}
.vocabulary-art__plant {
  fill: var(--status-success);
}
.guided-empty-state__guide {
  margin-top: var(--space-4);
  padding-top: var(--space-5);
  border-top: var(--border-width) solid var(--border-default);
}
.guided-empty-state__steps {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-rows: 1fr;
  gap: var(--space-3);
  margin: var(--space-4) 0;
  padding: 0;
  list-style: none;
}
.guide-step {
  --step-color: var(--status-info);
  --step-background: var(--status-info-bg);

  position: relative;
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
}
.guide-step--interactive {
  transition:
    border-color var(--motion),
    background var(--motion);
}
.guide-step--interactive:hover,
.guide-step--selected {
  border-color: var(--step-color);
  background: color-mix(in srgb, var(--step-background) 35%, var(--bg-subtle));
}
.guide-step__trigger {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  padding: 0;
  border: 0;
  border-radius: inherit;
  background: transparent;
  cursor: pointer;
}
.guide-step__trigger:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.guide-step--interactive:active {
  border-color: var(--step-color);
  background: var(--step-background);
}
.guide-step--business-term:hover,
.guide-step--business-term.guide-step--selected,
.guide-step--business-term:active {
  --step-color: var(--entity-glossary-color);
  --step-background: var(--entity-glossary-background);
}
.guide-step:nth-child(2) {
  --step-color: var(--status-success);
  --step-background: var(--status-success-bg);
}
.guide-step:nth-child(3) {
  --step-color: var(--entity-glossary-color);
  --step-background: var(--entity-glossary-background);
}
.guide-step:nth-child(4) {
  --step-color: var(--status-warning);
  --step-background: var(--status-warning-bg);
}
.guide-step__top {
  display: grid;
  grid-template-columns: var(--space-6) minmax(0, 1fr) var(--space-6);
  align-items: center;
  justify-items: center;
  margin-bottom: var(--space-3);
}
.guide-step__number {
  display: grid;
  width: var(--space-6);
  height: var(--space-6);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--step-background);
  color: var(--step-color);
  font-weight: var(--font-weight-card-title);
}
.guide-step__icon {
  width: var(--space-5);
  height: var(--space-5);
  color: var(--step-color);
}
.guide-step p {
  font-size: var(--font-size-caption);
}
.guided-empty-state__help {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
}
.guided-empty-state__help h4 {
  margin-bottom: var(--space-1);
}
.guided-empty-state__help p {
  font-size: var(--font-size-caption);
}
.guided-empty-state__book {
  flex-shrink: 0;
  width: var(--space-6);
  height: var(--space-6);
  color: var(--status-info);
}
@media (max-width: 1200px) {
  .guided-empty-state__steps {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 1024px) {
  .guided-empty-state__intro {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
  }
  .guided-empty-state__illustration {
    max-height: calc(var(--space-10) * 2);
  }
  .guided-empty-state__help {
    flex-wrap: wrap;
  }
  .guided-empty-state__help > div {
    flex: 1;
    min-width: 0;
  }
}
@media (max-width: 720px) {
  .guided-empty-state h2 {
    font-size: var(--font-size-section-heading);
  }
  .guided-empty-state__steps {
    grid-template-columns: minmax(0, 1fr);
  }
  .guided-empty-state__help {
    display: grid;
    grid-template-columns: var(--space-6) minmax(0, 1fr);
    align-items: start;
  }
}
</style>
