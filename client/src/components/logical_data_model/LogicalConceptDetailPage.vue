<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import { getLogicalConceptDetail, listLogicalAttributes } from '../../services/logicalDataModels';
import type { LogicalEntityDetail } from '../../services/generated/logical_entity_detail';
import type { LogicalAttributeDetail } from '../../services/generated/logical_attribute_detail';
import type { LogicalAttributeBrowsePage } from '../../services/generated/logical_attribute_browse_page';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceInformationCard from '../shared/MarketplaceInformationCard.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import LogicalIdentifierBadges from './LogicalIdentifierBadges.vue';

// Layer-link controls load only when an authorized visitor opens an edit destination.
const LogicalConceptLinkEditor = defineAsyncComponent(
  () => import('./LogicalConceptLinkEditor.vue'),
);

const props = defineProps<{
  modelId: number;
  conceptId: number;
  editing?: boolean;
  kind: 'entities' | 'attributes';
}>();
const detail = ref<LogicalEntityDetail | LogicalAttributeDetail | null>(null);
const loading = ref(true);
const error = ref('');
const businessOffset = ref(0);
const physicalOffset = ref(0);
const attributes = ref<LogicalAttributeBrowsePage | null>(null);
const attributeOffset = ref(0);
const attributesLoading = ref(false);
const attributesError = ref('');
let controller: AbortController | undefined;
let attributeController: AbortController | undefined;
const attribute = computed(() => (detail.value && 'entity' in detail.value ? detail.value : null));
const entity = computed(() =>
  detail.value && 'attribute_count' in detail.value ? detail.value : null,
);
const kindLabel = computed(() =>
  props.kind === 'attributes' ? 'Logical Attribute' : 'Logical Entity',
);
const breadcrumbs = computed(() => [
  {
    label: 'Logical Data Models',
    to: '#logical-data-models',
    entityType: 'logical_data_model' as const,
  },
  {
    label: detail.value?.model.name ?? 'Logical Data Model',
    to: `#logical-data-models/${props.modelId}/entities`,
    entityType: 'logical_data_model' as const,
  },
  ...(attribute.value
    ? [
        {
          label: attribute.value.entity.name,
          to: `#logical-data-models/${props.modelId}/entities/${attribute.value.entity.id}`,
          entityType: 'logical_entity' as const,
        },
      ]
    : []),
  {
    label: detail.value?.name ?? kindLabel.value,
    current: !props.editing,
    to: props.editing
      ? `#logical-data-models/${props.modelId}/${props.kind}/${props.conceptId}`
      : undefined,
    entityType:
      props.kind === 'attributes' ? ('logical_attribute' as const) : ('logical_entity' as const),
  },
  ...(props.editing ? [{ label: 'Edit links', current: true }] : []),
]);
const mappingSections = computed(() =>
  detail.value
    ? [
        {
          key: 'business' as const,
          title: 'Business context',
          page: detail.value.business_mappings,
        },
        {
          key: 'physical' as const,
          title: 'Physical implementations',
          page: detail.value.physical_mappings,
        },
      ]
    : [],
);
function date(value: string) {
  // Display recorded catalogue timestamps in the visitor's local date format.
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value));
}
async function load() {
  // A later selection or mapping page owns the response; older requests cannot replace it.
  controller?.abort();
  const active = new AbortController();
  controller = active;
  loading.value = true;
  error.value = '';
  try {
    const result = await getLogicalConceptDetail(
      props.modelId,
      props.kind,
      props.conceptId,
      businessOffset.value,
      physicalOffset.value,
      active.signal,
    );
    if (!active.signal.aborted) detail.value = result;
  } catch (caught) {
    if (!active.signal.aborted)
      error.value =
        caught instanceof ApiError && caught.status === 404
          ? `${kindLabel.value} not found in this published model.`
          : `${kindLabel.value} could not be loaded. Please try again.`;
  } finally {
    if (!active.signal.aborted) loading.value = false;
  }
}
async function loadAttributes() {
  // Attribute pagination is independent from the Entity identity and its mapping pages.
  attributeController?.abort();
  if (props.kind !== 'entities') return;
  const active = new AbortController();
  attributeController = active;
  attributesLoading.value = true;
  attributesError.value = '';
  try {
    const result = await listLogicalAttributes(
      props.conceptId,
      { offset: attributeOffset.value, limit: 10 },
      active.signal,
    );
    if (!active.signal.aborted) attributes.value = result;
  } catch {
    if (!active.signal.aborted)
      attributesError.value = 'Attributes could not be loaded. Please try again.';
  } finally {
    if (!active.signal.aborted) attributesLoading.value = false;
  }
}
function mappingPage(key: 'business' | 'physical', page: number) {
  // Each mapping collection retains its own place while the other stays unchanged.
  if (key === 'business') businessOffset.value = (page - 1) * 10;
  else physicalOffset.value = (page - 1) * 10;
  void load();
}
watch(
  () => [props.modelId, props.kind, props.conceptId],
  () => {
    // Discard the previous record before showing loading or an unavailable destination.
    detail.value = null;
    attributes.value = null;
    businessOffset.value = 0;
    physicalOffset.value = 0;
    attributeOffset.value = 0;
    void load();
    void loadAttributes();
  },
  { immediate: true },
);
watch(attributeOffset, loadAttributes);
onBeforeUnmount(() => {
  // Leaving either detail destination ends its pending catalogue reads.
  controller?.abort();
  attributeController?.abort();
});
const contributions = useContributionAccess(
  'logical_data_model',
  () => ({ resourceId: props.modelId }),
  'contribute',
);
</script>

<template>
  <!-- Match the model's full-width purple hero, integrated breadcrumb and capped content. -->
  <MarketplacePage
    hero-family="logical-data-model"
    background="image"
    :breadcrumbs="breadcrumbs"
    title-id="logical-concept-title"
    :aria-busy="loading"
  >
    <template #header>
      <MarketplacePageHeader
        hero-family="logical-data-model"
        embedded
        variant="banner"
        :title="
          detail?.name ??
          (loading ? `Loading ${kindLabel.toLowerCase()}…` : `${kindLabel} unavailable`)
        "
        :eyebrow="editing ? `Edit ${kindLabel} links` : kindLabel"
        :description="detail ? `${detail.code} · ${detail.model.name}` : ''"
        title-id="logical-concept-title"
        :show-brand-statement="false"
      >
        <template #leading
          ><EntityIcon
            :entity-type="kind === 'attributes' ? 'logical_attribute' : 'logical_entity'"
            size="xl"
            variant="soft"
        /></template>
        <template v-if="detail?.can_edit_links && !editing && contributions.allowed.value" #action>
          <a
            class="button button-secondary"
            :href="`#logical-data-models/${modelId}/${kind}/${conceptId}/edit`"
            >Edit links</a
          >
        </template>
        <template #metadata
          ><MarketplaceStatusBadge v-if="detail" label="Published" tone="success" with-indicator
        /></template>
      </MarketplacePageHeader>
    </template>
    <MarketplaceInformationCard v-if="loading && !detail" title="Loading details"
      ><p role="status">Loading {{ kindLabel.toLowerCase() }}…</p></MarketplaceInformationCard
    >
    <MarketplaceInformationCard v-else-if="error" title="Details unavailable"
      ><p role="alert">{{ error }}</p>
      <button type="button" class="secondary-button" @click="load">
        Retry
      </button></MarketplaceInformationCard
    >
    <MarketplaceDetailLayout v-else-if="detail" sidebar="expanded">
      <div class="logical-concept-detail__stack">
        <LogicalConceptLinkEditor
          v-if="editing && detail.can_edit_links"
          :model-id="modelId"
          :concept-id="conceptId"
          :kind="kind"
        />
        <MarketplaceInformationCard v-else-if="editing" title="Editing unavailable"
          ><p>
            You do not have permission to edit links in this Logical Data Model.
          </p></MarketplaceInformationCard
        >
        <MarketplaceInformationCard title="Definition"
          ><p>{{ detail.definition || 'No definition recorded.' }}</p></MarketplaceInformationCard
        >
        <MarketplaceInformationCard v-if="attribute" title="Attribute properties">
          <dl>
            <div>
              <dt>Entity</dt>
              <dd>
                <a :href="`#logical-data-models/${modelId}/entities/${attribute.entity.id}`">{{
                  attribute.entity.name
                }}</a>
              </dd>
            </div>
            <div>
              <dt>Logical data type</dt>
              <dd>{{ attribute.logical_data_type?.name ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Base data type</dt>
              <dd>{{ attribute.data_type ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Display type</dt>
              <dd>{{ attribute.display_type ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Length</dt>
              <dd>{{ attribute.length ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Precision</dt>
              <dd>{{ attribute.precision ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Scale</dt>
              <dd>{{ attribute.scale ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Identifier role</dt>
              <dd>
                <LogicalIdentifierBadges
                  :primary="attribute.is_primary_identifier"
                  :foreign="attribute.is_foreign_identifier"
                />
              </dd>
            </div>
            <div>
              <dt>Mandatory</dt>
              <dd>{{ attribute.is_mandatory ? 'Yes' : 'No' }}</dd>
            </div>
            <div>
              <dt>Functionally mandatory</dt>
              <dd>{{ attribute.is_functionally_mandatory ? 'Yes' : 'No' }}</dd>
            </div>
            <div>
              <dt>Personal data</dt>
              <dd>{{ attribute.is_personal_data ? 'Yes' : 'No' }}</dd>
            </div>
            <div>
              <dt>GDPR rating</dt>
              <dd>{{ attribute.gdpr_rating ?? 'Not specified' }}</dd>
            </div>
          </dl>
        </MarketplaceInformationCard>
        <MarketplaceInformationCard v-if="entity" title="Attributes">
          <p v-if="attributesLoading" role="status">Loading attributes…</p>
          <template v-else-if="attributesError"
            ><p role="alert">{{ attributesError }}</p>
            <button type="button" class="secondary-button" @click="loadAttributes">
              Retry attributes
            </button></template
          >
          <template v-else-if="attributes">
            <p v-if="!attributes.total">No published attributes in this entity.</p>
            <MarketplaceTableSurface
              v-else
              class="logical-concept-detail__table"
              label="Entity attributes"
              compact
            >
              <thead>
                <tr>
                  <th scope="col">Attribute</th>
                  <th scope="col">Definition</th>
                  <th scope="col">Data type</th>
                  <th scope="col">Identifier</th>
                  <th scope="col">Mandatory</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in attributes.items" :key="item.id">
                  <td>
                    <a :href="`#logical-data-models/${modelId}/attributes/${item.id}`">{{
                      item.name
                    }}</a>
                    <div class="logical-concept-detail__code">{{ item.code }}</div>
                  </td>
                  <td>{{ item.definition || '—' }}</td>
                  <td>{{ item.display_type || '—' }}</td>
                  <td>
                    <LogicalIdentifierBadges
                      :primary="item.is_primary_identifier"
                      :foreign="item.is_foreign_identifier"
                    />
                  </td>
                  <td>{{ item.is_mandatory ? 'Yes' : 'No' }}</td>
                </tr>
              </tbody>
            </MarketplaceTableSurface>
            <TechnicalMetadataPagination
              v-if="attributes.total > attributes.limit"
              :offset="attributes.offset"
              :count="attributes.items.length"
              :total="attributes.total"
              :page-size="attributes.limit"
              singular="attribute"
              plural="attributes"
              :loading="attributesLoading"
              @page="attributeOffset = ($event - 1) * 10"
            />
          </template>
        </MarketplaceInformationCard>
        <MarketplaceInformationCard
          v-for="section in mappingSections"
          :key="section.key"
          :title="editing ? `Current ${section.title.toLowerCase()}` : section.title"
        >
          <p v-if="!section.page.total">
            {{
              section.key === 'business'
                ? 'No readable active business mappings recorded.'
                : 'No active physical implementations recorded.'
            }}
          </p>
          <MarketplaceTableSurface
            v-else
            class="logical-concept-detail__table"
            :label="section.title"
            compact
          >
            <thead>
              <tr>
                <th scope="col">
                  {{ section.key === 'business' ? 'Business concept' : 'Data Asset' }}
                </th>
                <th scope="col">Type</th>
                <th scope="col">
                  {{ section.key === 'business' ? 'Collection' : 'Source system' }}
                </th>
                <th scope="col">Mapping type</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in section.page.items" :key="item.id">
                <td>
                  <a
                    :href="
                      section.key === 'business'
                        ? `#business-terms/${item.id}`
                        : `#assets/${item.id}`
                    "
                    >{{ item.name }}</a
                  >
                  <div v-if="item.qualified_name" class="logical-concept-detail__code">
                    {{ item.qualified_name }}
                  </div>
                </td>
                <td>{{ item.kind.replace(/_/g, ' ') }}</td>
                <td>{{ item.context || 'Not specified' }}</td>
                <td>
                  {{ item.mapping_type === 'UNSPECIFIED' ? 'Not specified' : item.mapping_type }}
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>
          <TechnicalMetadataPagination
            v-if="section.page.total > section.page.limit"
            :offset="section.page.offset"
            :count="section.page.items.length"
            :total="section.page.total"
            :page-size="section.page.limit"
            :singular="`${section.key} mapping`"
            :plural="`${section.key} mappings`"
            :loading="loading"
            @page="mappingPage(section.key, $event)"
          />
        </MarketplaceInformationCard>
      </div>
      <aside
        class="logical-concept-detail__stack"
        aria-label="Model context and record information"
      >
        <MarketplaceInformationCard title="Model context"
          ><dl>
            <div>
              <dt>Logical Data Model</dt>
              <dd>
                <a :href="`#logical-data-models/${modelId}/entities`">{{ detail.model.name }}</a>
              </dd>
            </div>
            <div>
              <dt>Model version</dt>
              <dd>{{ detail.model.version ?? 'Not specified' }}</dd>
            </div>
            <div>
              <dt>Data Domain</dt>
              <dd>
                <a
                  v-if="detail.model.data_domain"
                  :href="`#domains/${detail.model.data_domain.id}`"
                  >{{ detail.model.data_domain.name }}</a
                ><span v-else>Unassigned</span>
              </dd>
            </div>
            <div>
              <dt>Application Domain</dt>
              <dd>
                <a
                  v-if="detail.model.application_domain"
                  :href="`#application-domains/${detail.model.application_domain.id}`"
                  >{{ detail.model.application_domain.name }}</a
                ><span v-else>Unassigned</span>
              </dd>
            </div>
          </dl></MarketplaceInformationCard
        >
        <MarketplaceInformationCard title="Record information"
          ><dl>
            <div>
              <dt>Code</dt>
              <dd>{{ detail.code }}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>Published</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>{{ date(detail.created_at) }}</dd>
            </div>
            <div>
              <dt>Last updated</dt>
              <dd>{{ date(detail.updated_at) }}</dd>
            </div>
            <template v-if="entity"
              ><div>
                <dt>Published attributes</dt>
                <dd>{{ entity.attribute_count }}</dd>
              </div>
              <div>
                <dt>Primary identifier attributes</dt>
                <dd>{{ entity.primary_identifier_attribute_count }}</dd>
              </div>
              <div>
                <dt>Foreign identifier attributes</dt>
                <dd>{{ entity.foreign_identifier_attribute_count }}</dd>
              </div></template
            >
          </dl></MarketplaceInformationCard
        >
      </aside>
    </MarketplaceDetailLayout>
  </MarketplacePage>
</template>

<style scoped>
/* Detail sections and the sidebar follow the Business Term page's existing vertical rhythm. */
.logical-concept-detail__stack {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
/* Keep catalogue rows and secondary identifiers at the model browse pages' text sizes. */
.logical-concept-detail__table :deep(td) {
  font-size: var(--font-size-caption);
}
.logical-concept-detail__table :deep(td a) {
  font-size: var(--font-size-small);
}
.logical-concept-detail__code {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}
</style>
