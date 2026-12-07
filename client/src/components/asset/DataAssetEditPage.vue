<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { getEffectiveCapabilities } from '../../services/authorization';
import { computed, ref, watch } from 'vue';
import { ArrowLeft, Save } from '@lucide/vue';
import { ApiError, searchUserOwnerOptions, type User } from '../../services/auth';
import {
  assetStatusLabels,
  getAssetForEdit,
  updateAssetBusinessMetadata,
  type AssetEdit,
} from '../../services/assets';
import type { DomainStewardPerson } from '../../services/domains';
import AssetTypeIcon from './AssetTypeIcon.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import PersonSelect from '../shared/PersonSelect.vue';
import LogicalRepresentationEditor from '../shared/LogicalRepresentationEditor.vue';
import ClassificationCard from '../classification/ClassificationCard.vue';
import AssetTagsEditor from './AssetTagsEditor.vue';
import AssetBusinessTermEditor from './AssetBusinessTermEditor.vue';
import { useClassifications } from '../../composables/useClassifications';
import { classificationKey } from '../../services/classifications';
import {
  getAssetLogicalEditor,
  searchAssetLogicalOptions,
  updateAssetLogicalLink,
} from '../../services/assetLogicalLinks';

const props = defineProps<{ assetId: number; currentUser: User }>();
const emit = defineEmits<{
  saved: [assetId: number];
  cancel: [];
  'dirty-change': [dirty: boolean];
}>();

const asset = ref<AssetEdit | null>(null);
const definition = ref('');
const initialDefinition = ref('');
const selectedOwner = ref<DomainStewardPerson | null>(null);
const initialOwnerId = ref<number | null>(null);
const loading = ref(true);
const saving = ref(false);
const logicalLinkSaving = ref(false);
const tagsEditor = ref<InstanceType<typeof AssetTagsEditor> | null>(null);
const tagsDirty = ref(false);
const tagsBusy = ref(false);
const saveNotice = ref('');
const classificationTarget = computed(() => ({
  target_type: 'DATA_ASSET' as const,
  target_id: props.assetId,
}));
const classificationBatch = useClassifications(() =>
  asset.value ? [classificationTarget.value] : [],
);
const classification = computed(() =>
  classificationBatch.items.value.get(classificationKey(classificationTarget.value)),
);
// Source custody authorizes Asset-side maintenance of the canonical logical implementation.
const logicalApi = {
  read: getAssetLogicalEditor,
  search: searchAssetLogicalOptions,
  save: updateAssetLogicalLink,
};
const notFound = ref(false);
const forbidden = ref(false);
const loadError = ref('');
const saveError = ref('');
const ownerError = ref('');
const definitionMaxLength = 1000;
let loadRequest = 0;

// Server capabilities include direct and inherited custody, without browser role inference.
const canManage = ref(false);
const assetName = computed(() => asset.value?.display_name || asset.value?.name || '');
const metadataDirty = computed(
  () =>
    definition.value.trim() !== initialDefinition.value ||
    (selectedOwner.value?.id ?? null) !== initialOwnerId.value,
);
const dirty = computed(() => metadataDirty.value || tagsDirty.value);
const definitionError = computed(() =>
  definition.value.length > definitionMaxLength
    ? `Definition must be no more than ${definitionMaxLength} characters.`
    : '',
);
const saveDisabled = computed(
  () =>
    loading.value ||
    !canManage.value ||
    saving.value ||
    logicalLinkSaving.value ||
    tagsBusy.value ||
    !!definitionError.value ||
    !!ownerError.value ||
    !dirty.value,
);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Data assets', href: '#assets' },
  ...(asset.value ? [{ label: assetName.value, href: `#assets/${asset.value.id}` }] : []),
  { label: 'Edit' },
]);

function statusTone(status: AssetEdit['status']): 'neutral' | 'success' | 'warning' {
  if (status === 'active') return 'success';
  if (status === 'deprecated' || status === 'missing') return 'warning';
  return 'neutral';
}

function assetTypeIconCode(name: string): string {
  return name
    .toLocaleLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_|_$/g, '');
}

async function loadAsset() {
  const request = ++loadRequest;
  loading.value = true;
  notFound.value = false;
  forbidden.value = false;
  loadError.value = '';
  saveError.value = '';
  saveNotice.value = '';
  tagsDirty.value = false;
  asset.value = null;

  canManage.value = false;
  try {
    const capabilities = await getEffectiveCapabilities('data_asset', {
      resourceId: props.assetId,
    });
    if (request !== loadRequest) return;
    canManage.value = capabilities.edit === true;
    if (!canManage.value && !capabilities.manage_logical_mappings) {
      forbidden.value = true;
      return;
    }
    const result = await getAssetForEdit(props.assetId);
    if (request !== loadRequest) return;
    asset.value = result;
    definition.value = result.description ?? '';
    initialDefinition.value = definition.value.trim();
    selectedOwner.value = result.owner
      ? {
          id: result.owner.id,
          display_name: result.owner.display_name,
          email: result.owner.email,
        }
      : null;
    initialOwnerId.value = result.owner?.id ?? null;
    emit('dirty-change', false);
  } catch (error) {
    if (request !== loadRequest) return;
    if (error instanceof ApiError && error.status === 404) notFound.value = true;
    else if (error instanceof ApiError && error.status === 403) forbidden.value = true;
    else loadError.value = 'Data asset could not be loaded. Please try again.';
  } finally {
    if (request === loadRequest) loading.value = false;
  }
}

async function searchOwners(query: string, signal?: AbortSignal): Promise<DomainStewardPerson[]> {
  const result = await searchUserOwnerOptions(query, signal);
  return result.items;
}

async function save() {
  if (!(await contributions.check())) return;
  if (saveDisabled.value || !asset.value || !canManage.value) return;

  const payload: {
    description?: string;
    data_owner_id?: number | null;
  } = {};
  const normalizedDefinition = definition.value.trim();
  if (normalizedDefinition !== initialDefinition.value) {
    payload.description = normalizedDefinition;
  }
  const ownerId = selectedOwner.value?.id ?? null;
  if (ownerId !== initialOwnerId.value) payload.data_owner_id = ownerId;

  saving.value = true;
  saveError.value = '';
  saveNotice.value = '';
  ownerError.value = '';
  let detailsSaved = false;
  try {
    if (metadataDirty.value) {
      const result = await updateAssetBusinessMetadata(props.assetId, payload);
      definition.value = result.description ?? '';
      initialDefinition.value = definition.value.trim();
      selectedOwner.value = result.owner
        ? {
            id: result.owner.id,
            display_name: result.owner.display_name,
            email: result.owner.email,
          }
        : null;
      initialOwnerId.value = result.owner?.id ?? null;
      detailsSaved = true;
    }
    // Relationship APIs retain their own authority and reviewed-selection conflict checks.
    if (tagsDirty.value && !(await tagsEditor.value?.save())) {
      saveNotice.value = detailsSaved
        ? 'Asset details saved, but tags were not saved. Review the Tags card and retry. Logical representation is saved separately.'
        : 'Tags were not saved. Review the Tags card and retry.';
      return;
    }
    emit('dirty-change', false);
    emit('saved', props.assetId);
  } catch (error) {
    if (
      error instanceof ApiError &&
      error.status === 404 &&
      error.message.toLocaleLowerCase().includes('owner')
    ) {
      ownerError.value = 'That user is no longer available. Search for another owner.';
    } else if (error instanceof ApiError && error.status === 403) {
      // Revoked permission blocks submission while retaining the authored definition and pending ownership choice.
      canManage.value = false;
      saveError.value = `${error.message} Your entered values are kept.`;
      await contributions.check();
    } else if (error instanceof ApiError && error.status === 422) {
      if (definition.value.length > definitionMaxLength) {
        saveError.value = definitionError.value;
      } else {
        saveError.value = error.message;
      }
    } else {
      saveError.value = 'Data asset changes could not be saved. Please try again.';
    }
  } finally {
    saving.value = false;
  }
}

watch(dirty, (value) => emit('dirty-change', value));
watch([() => props.assetId, () => props.currentUser.id], loadAsset, { immediate: true });
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('data_asset', () => ({ resourceId: props.assetId }));
</script>

<template>
  <div class="data-asset-edit-page app-container">
    <AppBreadcrumb :items="breadcrumbItems" />

    <section v-if="forbidden" class="data-asset-edit-state" aria-labelledby="asset-forbidden-title">
      <h1 id="asset-forbidden-title">Access denied</h1>
      <p role="alert">You do not have permission to edit this data asset.</p>
      <a class="data-asset-edit-link" :href="`#assets/${assetId}`">
        Back to data asset <ArrowLeft aria-hidden="true" />
      </a>
    </section>
    <section v-else-if="loading" class="data-asset-edit-loading" role="status">
      <span class="data-asset-edit-loading__line"></span>
      <span class="data-asset-edit-loading__line"></span>
      <span class="data-asset-edit-loading__card"></span>
      Loading data asset…
    </section>
    <section v-else-if="notFound" class="data-asset-edit-state">
      <h1>Data asset not found</h1>
      <p>The requested data asset could not be found or is no longer available.</p>
      <a class="data-asset-edit-link" href="#assets">Back to data assets</a>
    </section>
    <section v-else-if="loadError" class="data-asset-edit-state" role="alert">
      <p>{{ loadError }}</p>
      <button class="data-asset-edit-secondary" type="button" @click="loadAsset">Retry</button>
    </section>

    <template v-else-if="asset">
      <header class="data-asset-edit-hero">
        <AssetTypeIcon
          :code="assetTypeIconCode(asset.asset_type.name)"
          class="data-asset-edit-hero__icon asset-type-icon--large"
        />
        <div class="data-asset-edit-hero__content">
          <p class="data-asset-edit-hero__eyebrow">{{ asset.asset_type.name }}</p>
          <h1>Edit data asset</h1>
          <div class="data-asset-edit-hero__identity">
            <p class="data-asset-edit-hero__name">{{ assetName }}</p>
            <MarketplaceStatusBadge
              :label="assetStatusLabels[asset.status]"
              :tone="statusTone(asset.status)"
            />
            <span class="data-asset-edit-type-pill">{{ asset.asset_type.name }}</span>
          </div>
          <p v-if="asset.external_qualified_name" class="data-asset-edit-hero__qualified">
            {{ asset.external_qualified_name }}
          </p>
          <p v-if="asset.source_system" class="data-asset-edit-hero__source">
            Source system · {{ asset.source_system.name }}
          </p>
        </div>
      </header>

      <ContributionNotice :message="contributions.message.value" />
      <div class="data-asset-edit-grid">
        <section class="data-asset-edit-card" aria-labelledby="asset-information-title">
          <header class="data-asset-edit-card__header">
            <h2 id="asset-information-title">Asset information</h2>
            <p>Maintain the business definition and accountability for this data asset.</p>
          </header>

          <form id="asset-details-form" @submit.prevent="save">
            <div class="data-asset-edit-field">
              <label for="asset-definition">Definition</label>
              <div class="data-asset-edit-textarea-shell">
                <textarea
                  id="asset-definition"
                  v-model="definition"
                  :disabled="saving || logicalLinkSaving || !contributions.allowed.value"
                  :maxlength="definitionMaxLength"
                  :aria-invalid="definitionError ? 'true' : undefined"
                  :aria-describedby="
                    definitionError
                      ? 'asset-definition-help asset-definition-error asset-definition-count'
                      : 'asset-definition-help asset-definition-count'
                  "
                  rows="3"
                ></textarea>
                <span id="asset-definition-count" class="data-asset-edit-counter">
                  {{ definition.length }}/{{ definitionMaxLength }}
                </span>
              </div>
              <p id="asset-definition-help" class="data-asset-edit-help">
                Provide a clear and concise definition of this data asset.
              </p>
              <p
                v-if="definitionError"
                id="asset-definition-error"
                class="data-asset-edit-error"
                role="alert"
              >
                {{ definitionError }}
              </p>
            </div>

            <div class="data-asset-edit-field">
              <PersonSelect
                id="asset-data-owner"
                v-model="selectedOwner"
                label="Data asset owner"
                :search="searchOwners"
                :required="false"
                :search-on-mount="false"
                :disabled="saving || logicalLinkSaving || !contributions.allowed.value"
                :field-error="ownerError"
                helper-text="Select the person responsible for this data asset."
              />
            </div>

            <p v-if="saveError" class="data-asset-edit-error" role="alert">{{ saveError }}</p>
          </form>
        </section>
        <div class="data-asset-edit-metadata">
          <ClassificationCard
            :key="asset.id"
            :target="classificationTarget"
            :entity-name="assetName"
            :asset-type="asset.asset_type.code"
            :result="classification"
            :loading="classificationBatch.loading.value"
            :error="classificationBatch.error.value"
            :can-manage="
              currentUser.role === 'admin' &&
              !saving &&
              !logicalLinkSaving &&
              contributions.allowed.value
            "
            @retry="classificationBatch.reload"
            @saved="classificationBatch.reload"
          >
            <p class="data-asset-edit-help">
              One direct confidentiality level; inherited levels still apply. Administrators save
              classification separately after reviewing its impact.
            </p>
          </ClassificationCard>
          <AssetTagsEditor
            class="data-asset-edit-card"
            :key="asset.id"
            ref="tagsEditor"
            :asset-id="asset.id"
            :disabled="saving || logicalLinkSaving || !contributions.allowed.value"
            @dirty-change="tagsDirty = $event"
            @busy="tagsBusy = $event"
            @saved="classificationBatch.reload"
          />
        </div>
        <LogicalRepresentationEditor
          v-if="['table', 'collection', 'column', 'field'].includes(asset.asset_type.code)"
          class="data-asset-edit-card data-asset-edit-logical glossary-form-field--full"
          :identity="asset.id"
          :attribute="['column', 'field'].includes(asset.asset_type.code)"
          :api="logicalApi"
          :contribution-resource="'data_asset'"
          details-label="asset details"
          id-prefix="asset-logical"
          :disabled="saving"
          @busy="logicalLinkSaving = $event"
        />
        <AssetBusinessTermEditor
          v-if="canManage && asset.status !== 'archived'"
          :key="asset.id"
          class="data-asset-edit-card data-asset-edit-business-terms glossary-form-field--full"
          :asset-id="asset.id"
          :disabled="saving || logicalLinkSaving || !contributions.allowed.value"
        />
        <footer class="data-asset-edit-actions glossary-form-field--full">
          <p v-if="saveNotice" class="data-asset-edit-error" role="alert">{{ saveNotice }}</p>
          <div class="data-asset-edit-action-buttons">
            <button
              class="data-asset-edit-secondary"
              type="button"
              :disabled="saving || logicalLinkSaving"
              @click="emit('cancel')"
            >
              Cancel
            </button>
            <button
              class="data-asset-edit-primary"
              type="submit"
              form="asset-details-form"
              :disabled="saveDisabled || !contributions.allowed.value"
            >
              <Save aria-hidden="true" />{{ saving ? 'Saving…' : 'Save changes' }}
            </button>
          </div>
        </footer>
      </div>
    </template>
  </div>
</template>

<style scoped>
.data-asset-edit-page {
  padding-block: var(--space-4) var(--space-5);
}
.data-asset-edit-state {
  padding: var(--space-8) var(--space-4);
  color: var(--fg-secondary);
  text-align: center;
}
.data-asset-edit-state h1 {
  color: var(--fg-heading);
}
.data-asset-edit-state p {
  margin-block: var(--space-2);
}
.data-asset-edit-state button,
.data-asset-edit-state a {
  margin-top: var(--space-3);
}
.data-asset-edit-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.data-asset-edit-link svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.data-asset-edit-loading {
  display: grid;
  max-width: 1000px;
  gap: var(--space-3);
  color: var(--fg-secondary);
}
.data-asset-edit-loading__line,
.data-asset-edit-loading__card {
  display: block;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.data-asset-edit-loading__line {
  width: 40%;
  height: var(--space-4);
}
.data-asset-edit-loading__card {
  height: 240px;
  margin-top: var(--space-4);
}
.data-asset-edit-hero {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding-block: var(--space-3) var(--space-4);
}
.data-asset-edit-hero__icon {
  width: var(--space-8);
  height: var(--space-8);
  flex-shrink: 0;
  border-radius: var(--radius-card);
}
.data-asset-edit-hero__icon :deep(svg) {
  width: var(--space-5);
  height: var(--space-5);
}
.data-asset-edit-hero__content {
  min-width: 0;
}
.data-asset-edit-hero__eyebrow {
  margin: 0 0 var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  text-transform: uppercase;
}
.data-asset-edit-hero h1 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-page-heading);
  line-height: var(--line-height-page-title);
}
.data-asset-edit-hero__name {
  margin: 0;
  overflow-wrap: anywhere;
  color: var(--fg-primary);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-semibold);
}
.data-asset-edit-hero__qualified,
.data-asset-edit-hero__source {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.data-asset-edit-hero__identity {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-1);
}
.data-asset-edit-type-pill {
  display: inline-flex;
  min-height: 24px;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.data-asset-edit-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-asset-edit-card__header {
  margin-bottom: var(--space-3);
}
.data-asset-edit-card__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.data-asset-edit-card__header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-asset-edit-card form {
  display: grid;
  gap: var(--space-4);
}
.data-asset-edit-field {
  display: grid;
  gap: var(--space-2);
}
.data-asset-edit-field > label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.data-asset-edit-textarea-shell {
  position: relative;
}
.data-asset-edit-textarea-shell textarea {
  display: block;
  width: 100%;
  padding: var(--space-2) var(--space-3) var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  resize: vertical;
}
.data-asset-edit-textarea-shell textarea:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  border-color: var(--focus-ring);
}
.data-asset-edit-textarea-shell textarea[aria-invalid='true'] {
  border-color: var(--status-danger);
}
.data-asset-edit-counter {
  position: absolute;
  right: var(--space-3);
  bottom: var(--space-1);
  pointer-events: none;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.data-asset-edit-help,
.data-asset-edit-error {
  margin: 0;
  font-size: var(--font-size-caption);
}
.data-asset-edit-help {
  color: var(--fg-secondary);
}
.data-asset-edit-error {
  color: var(--status-danger);
}
.data-asset-edit-actions {
  display: grid;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
.data-asset-edit-action-buttons {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.data-asset-edit-grid {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
  gap: var(--space-4);
}
.data-asset-edit-metadata {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: var(--space-4);
}
/* Keep the logical link's separate save close to its two selectors. */
.data-asset-edit-logical > :deep(h2),
.data-asset-edit-business-terms > :deep(h2),
.data-asset-edit-logical :deep(.glossary-edit-card__header) {
  margin-bottom: var(--space-2);
}
.data-asset-edit-logical :deep(.glossary-form-actions) {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
}
.data-asset-edit-logical :deep(.glossary-form-grid > .glossary-form-field--full) {
  grid-column: auto;
}
.data-asset-edit-primary,
.data-asset-edit-secondary {
  display: inline-flex;
  min-height: var(--form-control-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding-inline: var(--space-4);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.data-asset-edit-primary {
  border: 1px solid var(--action-bg);
  background: var(--action-bg);
  color: var(--action-text);
}
.data-asset-edit-primary:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.data-asset-edit-secondary {
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.data-asset-edit-secondary:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.data-asset-edit-primary:disabled,
.data-asset-edit-secondary:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.data-asset-edit-primary svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.data-asset-edit-page :focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 900px) {
  .data-asset-edit-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 700px) {
  .data-asset-edit-hero {
    align-items: flex-start;
    gap: var(--space-3);
  }
  .data-asset-edit-hero h1 {
    font-size: var(--font-size-section-heading);
  }
  .data-asset-edit-action-buttons {
    align-items: stretch;
    flex-direction: column-reverse;
  }
  .data-asset-edit-actions button {
    width: 100%;
  }
}
</style>
