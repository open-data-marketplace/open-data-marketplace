<script setup lang="ts">
import { ArrowRight, CodeXml, Layers3, Search } from '@lucide/vue';
import { computed, nextTick, ref } from 'vue';
import DeveloperApiReference from './DeveloperApiReference.vue';
import { defaultReferenceOperation } from '../../services/developerApiReference';
import DeveloperQuickstart from './DeveloperQuickstart.vue';
import DeveloperMcpReference from './DeveloperMcpReference.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';

// The overview links to introductory examples for the supported External application workflows.
const capabilities = [
  {
    id: 'products',
    title: 'Data Products',
    entity: 'data_product',
    description: 'Discover published Data Products and publish releases.',
    endpoint: '/application/data-products',
  },
  {
    id: 'glossaries',
    title: 'Glossaries and Terms',
    entity: 'glossary',
    description:
      'Search public Glossaries and Terms, maintain drafts and publish Term content with separate grants.',
    endpoint: '/application/glossaries',
  },
  {
    id: 'responsibilities',
    title: 'Domain responsibilities',
    entity: 'data_domain',
    description: 'Find domain owners and stewards by User ID and name.',
    endpoint: '/application/domain/responsibilities',
  },
  {
    id: 'quality',
    title: 'Data Quality',
    entity: 'data_quality',
    description: 'Discover Checks and publish Results for application-owned Checks.',
    endpoint: '/application/data-quality/checks',
  },
  {
    id: 'assets',
    title: 'Asset discovery',
    description: 'Search Assets, inspect relationships, and update descriptions and Data Owners.',
    endpoint: '/application/assets',
  },
  {
    id: 'lineage',
    title: 'Lineage',
    description:
      'Read persisted lineage and maintain application-owned data flows with separate grants.',
    endpoint: '/application/assets/{asset_id}/lineage',
  },
  {
    id: 'manual-sources',
    title: 'Manual Asset maintenance',
    description:
      'Maintain Manual Source Assets with a separately granted per-source authorization.',
    endpoint: '/manual-sources/{source_code}/assets',
  },
  {
    id: 'issues',
    title: 'Issues',
    description: 'Read and report Issues, add evidence, and update progress for human review.',
    endpoint: '/application/issues',
  },
  {
    id: 'scanning',
    title: 'Catalog scanning',
    description: 'Queue a catalog scan and track its status.',
    endpoint: '/application/scan-scope',
  },
] as const;

const sections = [
  { id: 'overview', label: 'Overview' },
  { id: 'guides', label: 'Guides' },
  { id: 'reference', label: 'API reference' },
  { id: 'mcp', label: 'MCP reference' },
] as const;
const props = withDefaults(defineProps<{ routeQuery?: string }>(), { routeQuery: '' });
const emit = defineEmits<{ navigate: [route: string] }>();
const route = computed(() => new URLSearchParams(props.routeQuery));
const section = computed(
  () => sections.find(({ id }) => id === route.value.get('section'))?.id ?? 'overview',
);
const currentGuide = computed(() => route.value.get('guide') ?? 'quickstart');
const currentOperation = computed(() => route.value.get('operation') ?? undefined);
const referenceHeading = ref<InstanceType<typeof DeveloperApiReference>>();
const quickstartHeading = ref<InstanceType<typeof DeveloperQuickstart>>();

function selectSection(id: string, operation = defaultReferenceOperation) {
  // Keep portal views in Marketplace's hash history so reference URLs are shareable.
  const query = new URLSearchParams();
  if (id !== 'overview') query.set('section', id);
  if (id === 'reference') query.set('operation', operation);
  if (id === 'mcp' && operation !== defaultReferenceOperation) query.set('tool', operation);
  emit('navigate', `developer-portal${query.size ? `?${query}` : ''}`);
}

async function openSection(id: 'guides' | 'reference', capability?: (typeof capabilities)[number]) {
  // Move focus from the removed overview card to the content it opened.
  const operation = capability ? `group:${capability.id}` : defaultReferenceOperation;
  selectSection(id, operation);
  await nextTick();
  if (id === 'guides') quickstartHeading.value?.focusHeading();
  else referenceHeading.value?.focusHeading();
}

async function openGuide(id: string, event?: MouseEvent) {
  // Keep guide selection shareable and move keyboard focus to the new guide.
  if (event?.metaKey || event?.ctrlKey || event?.shiftKey || event?.altKey) return;
  event?.preventDefault();
  const query = new URLSearchParams({ section: 'guides', guide: id });
  emit('navigate', `developer-portal?${query}`);
  await nextTick();
  quickstartHeading.value?.focusHeading();
}

// Shell variables keep credentials and deployment URLs out of shared examples.
function example(endpoint: string) {
  return [
    'curl "$BASE_URL' + endpoint + '"',
    '  -H "Authorization: Bearer $APPLICATION_TOKEN"',
  ].join(' \\' + '\n');
}
</script>

<template>
  <MarketplacePage
    title="Developer portal"
    title-id="developer-portal-title"
    description="Build integrations with Marketplace APIs and MCP tools."
    :breadcrumbs="[{ label: 'Developer portal', icon: 'document', current: true }]"
    gradient="linear-gradient(110deg, color-mix(in srgb, var(--entity-data-product-background) 52%, var(--bg-surface)), var(--bg-surface))"
    action-scope="page"
  >
    <template #leading>
      <EntityIconBadge
        :icon="CodeXml"
        size="medium"
        class="developer-portal__tile developer-portal__code-icon"
      />
    </template>
    <template v-if="section === 'overview'" #actions>
      <button class="button button-primary" type="button" @click="openSection('guides')">
        Start quickstart
      </button>
    </template>
    <template #navigation>
      <MarketplacePageNavigation
        :class="{ 'developer-portal__detail-nav': section !== 'overview' }"
        scope="page"
        mode="sections"
        aria-label="Developer portal"
        :items="sections"
        :active-id="section"
        @select="(id) => selectSection(id)"
      />
    </template>

    <!-- The quickstart is the first action, followed by the available integration capabilities. -->
    <div v-if="section === 'overview'" class="developer-portal__overview">
      <section class="developer-portal__card developer-portal__quickstart">
        <EntityIconBadge
          :icon="CodeXml"
          size="medium"
          class="developer-portal__tile developer-portal__code-icon"
        />
        <div>
          <h2>Make your first API call</h2>
          <p>
            Register an External application, get a token and list Data Products in its Data Domain.
          </p>
        </div>
        <button class="button button-secondary" type="button" @click="openSection('guides')">
          Open quickstart <ArrowRight aria-hidden="true" />
        </button>
      </section>

      <div class="developer-portal__capabilities">
        <section
          v-for="capability in capabilities"
          :key="capability.id"
          class="developer-portal__card developer-portal__capability"
          :class="{
            'developer-portal__capability--wide': capability.id === 'scanning',
          }"
        >
          <EntityIconBadge
            v-if="'entity' in capability"
            :entity-type="capability.entity"
            size="medium"
            class="developer-portal__tile"
          />
          <EntityIconBadge
            v-else-if="capability.id === 'assets'"
            :icon="Layers3"
            size="medium"
            class="developer-portal__tile developer-portal__asset-icon"
          />
          <EntityIconBadge
            v-else
            :icon="Search"
            size="medium"
            class="developer-portal__tile developer-portal__scan-icon"
          />
          <div class="developer-portal__capability-content">
            <div>
              <h2>{{ capability.title }}</h2>
              <p>{{ capability.description }}</p>
            </div>
            <button
              class="developer-portal__api"
              type="button"
              :aria-label="`View ${capability.title} API`"
              @click="openSection('reference', capability)"
            >
              View API <ArrowRight aria-hidden="true" />
            </button>
          </div>
        </section>
      </div>
    </div>

    <DeveloperQuickstart
      v-else-if="section === 'guides'"
      ref="quickstartHeading"
      :guide-id="currentGuide"
      @select="openGuide"
      :request-example="example(capabilities[0].endpoint)"
    />

    <DeveloperMcpReference
      v-else-if="section === 'mcp'"
      :tool-name="route.get('tool') ?? undefined"
      @select="(name) => selectSection('mcp', name)"
    />
    <DeveloperApiReference
      v-else
      ref="referenceHeading"
      :operation-id="currentOperation"
      @select="(id) => selectSection('reference', id)"
    />
  </MarketplacePage>
</template>

<style scoped>
.developer-portal__detail-nav :deep([aria-current='page']) {
  border-bottom-color: var(--navigation-active-indicator);
}
.developer-portal__overview,
.developer-portal__capabilities {
  display: grid;
  gap: var(--space-5);
}
.developer-portal__capabilities {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.developer-portal__overview {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.developer-portal__card {
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.developer-portal__card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.developer-portal__card p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
.developer-portal__quickstart,
.developer-portal__capability {
  display: flex;
  align-items: flex-start;
  gap: var(--space-5);
}
.developer-portal__quickstart {
  align-items: center;
}
.developer-portal__quickstart .button {
  margin-inline-start: auto;
  white-space: nowrap;
}
.developer-portal__capability--wide {
  grid-column: 1 / -1;
}
.developer-portal__tile {
  width: var(--space-9);
  height: var(--space-9);
  border-radius: var(--radius-card);
}
.developer-portal__tile :deep(svg) {
  width: var(--space-6);
  height: var(--space-6);
}
.developer-portal__capability--wide .developer-portal__capability-content {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  column-gap: var(--space-5);
}
.developer-portal__code-icon {
  background: var(--entity-data-product-background);
  color: var(--entity-data-product-color);
}
.developer-portal__asset-icon {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.developer-portal__scan-icon {
  background: var(--entity-glossary-background);
  color: var(--entity-glossary-color);
}
.developer-portal__api {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border: 0;
  margin: var(--space-4) 0 0;
  background: transparent;
  color: var(--fg-heading);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.developer-portal__api:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.developer-portal__api svg,
.developer-portal__quickstart .button svg {
  width: var(--space-4);
  height: var(--space-4);
}
.developer-portal__capability--wide .developer-portal__api {
  margin-block-start: 0;
}
@media (width <= 860px) {
  .developer-portal__capabilities {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (width <= 620px) {
  .developer-portal__capabilities {
    grid-template-columns: minmax(0, 1fr);
  }
  .developer-portal__tile {
    width: var(--space-8);
    height: var(--space-8);
  }
  .developer-portal__tile :deep(svg) {
    width: var(--space-5);
    height: var(--space-5);
  }
  .developer-portal__quickstart {
    flex-wrap: wrap;
    align-items: flex-start;
  }
  .developer-portal__quickstart .button {
    margin-inline-start: 0;
  }
}
</style>
