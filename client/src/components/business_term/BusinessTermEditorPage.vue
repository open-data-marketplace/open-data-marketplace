<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import { entityVisualTokens } from '../shared/entityVisuals';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError, getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import {
  createBusinessTerm,
  getBusinessTerm,
  getPublishedRevision,
  getWorkingRevision,
  publishWorkingRevision,
  saveWorkingRevision,
  suggestBusinessTermDefinition,
  updateReferenceDefinition,
  type BusinessTerm,
  type TermProperty,
} from '../../services/businessTerms';
import type { Glossary } from '../../services/glossaries';
import { listGlossaries } from '../../services/glossaries';
import { getDomain } from '../../services/domains';
import { getEffectiveCapabilities } from '../../services/authorization';
import GlossaryEditorShell from '../business_glossary/GlossaryEditorShell.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import TermRelationshipsSection from '../relationship/TermRelationshipsSection.vue';
import BusinessTermHelpCard from './BusinessTermHelpCard.vue';
import BusinessTermInformationCard from './BusinessTermInformationCard.vue';
import BusinessTermAssetsEditor from './BusinessTermAssetsEditor.vue';
import BusinessTermForm from './BusinessTermForm.vue';
import BusinessLogicalLinkEditor from './BusinessLogicalLinkEditor.vue';

const agentAvailable = useAgentAvailability();
// Business layer creation carries the catalogue's identity into the authoring workflow.
const layerVisuals = entityVisualTokens('business_layer');

const props = defineProps<{
  currentUser: User;
  initialGlossaryId?: number;
  businessLayer?: boolean;
  termId?: number;
}>();
const emit = defineEmits<{ created: []; saved: []; cancel: [] }>();

const term = ref<BusinessTerm | null>(null);
const glossaries = ref<Glossary[]>([]);
const users = ref<UserIdentity[]>([]);
const glossaryId = ref<number | null>(props.initialGlossaryId ?? null);
const parentId = ref<number | null>(null);
const kind = ref<NonNullable<BusinessTerm['kind']>>(
  props.businessLayer ? 'business_object' : 'business_term',
);
const kindLabel = computed(() =>
  kind.value === 'business_object'
    ? 'Business Object'
    : kind.value === 'business_attribute'
      ? 'Business Attribute'
      : 'Business Term',
);
const collectionContext = computed(() => props.businessLayer || kind.value !== 'business_term');
const isLayer = computed(() => kind.value !== 'business_term');
const isVirtualReference = computed(() => isLayer.value && term.value?.is_imported === true);
const name = ref('');
const definition = ref('');
const status = ref<'draft' | 'published'>('draft');
const ownerId = ref<number | null>(props.currentUser.id);
const properties = ref<TermProperty[]>([]);
const changeReason = ref('');
const loading = ref(true);
const saving = ref(false);
const logicalLinkSaving = ref(false);
const suggesting = ref(false);
const suggestionError = ref('');
const suggestionMessage = ref('');
let suggestionController: AbortController | null = null;
const loadError = ref('');
const glossaryError = ref('');
const ownerError = ref('');
const saveError = ref('');
const termForm = ref<InstanceType<typeof BusinessTermForm> | null>(null);
const logicalEditor = ref<InstanceType<typeof BusinessLogicalLinkEditor> | null>(null);

const isEdit = computed(() => props.termId !== undefined);
const canEditOwner = ref(false);
const canManage = ref(false);
const canPublish = ref(false);
const selectedGlossary = computed(() =>
  glossaries.value.find((glossary) => glossary.id === glossaryId.value),
);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  {
    label: collectionContext.value ? 'Business layer' : 'Glossaries',
    href: collectionContext.value ? '#business-layer' : '#glossary',
  },
  ...(selectedGlossary.value
    ? [
        {
          label: selectedGlossary.value.name,
          href: collectionContext.value
            ? `#business-layer/collections/${selectedGlossary.value.id}`
            : `#glossary/${selectedGlossary.value.id}`,
        },
      ]
    : []),
  ...(isEdit.value && term.value
    ? [{ label: term.value.name, href: `#business-terms/${term.value.id}` }]
    : []),
  { label: isEdit.value ? 'Edit' : `Create ${kindLabel.value.toLowerCase()}` },
]);

function resetForm() {
  // Leaving or reloading an editor must not apply an earlier term's AI response.
  suggestionController?.abort();
  suggestionController = null;
  suggesting.value = false;
  suggestionError.value = '';
  suggestionMessage.value = '';
  term.value = null;
  glossaries.value = [];
  users.value = canEditOwner.value ? [] : [props.currentUser];
  canManage.value = false;
  canPublish.value = false;
  canEditOwner.value = false;
  glossaryId.value = props.initialGlossaryId ?? null;
  parentId.value = null;
  kind.value = props.businessLayer ? 'business_object' : 'business_term';
  name.value = '';
  definition.value = '';
  status.value = 'draft';
  ownerId.value = props.currentUser.id;
  properties.value = [];
  changeReason.value = '';
  loadError.value = '';
  glossaryError.value = '';
  ownerError.value = '';
  saveError.value = '';
}

async function load() {
  loading.value = true;
  resetForm();
  try {
    if (props.termId !== undefined) {
      try {
        term.value = await getBusinessTerm(props.termId);
        kind.value = term.value.kind ?? 'business_term';
      } catch {
        loadError.value = 'Business term could not be loaded. Please try again.';
        return;
      }
      try {
        const capabilities = await getEffectiveCapabilities(kind.value, {
          resourceId: term.value.id,
        });
        canManage.value = capabilities.edit === true;
        // Publication and archiving share governance authority; a missing draft only hides the immediate publish action.
        canPublish.value = capabilities.publish === true || capabilities.archive === true;
        canEditOwner.value = capabilities.manage_ownership === true;
      } catch {
        loadError.value = 'Governance permissions could not be verified.';
        return;
      }
      if (!canManage.value) return;
      glossaryId.value = term.value.glossary_id;
      parentId.value = term.value.parent_id;
      name.value = term.value.name;
      definition.value = term.value.definition;
      status.value = term.value.status;
      ownerId.value = term.value.business_term_owner_id;
      try {
        // Local review packages must not replace the reference's effective definition or kind.
        if (!isVirtualReference.value || term.value.published_revision_id) {
          const revision =
            !isVirtualReference.value && term.value.working_revision_id
              ? await getWorkingRevision(term.value.id)
              : await getPublishedRevision(term.value.id);
          if (!isVirtualReference.value) {
            kind.value = revision.kind ?? 'business_term';
            name.value = revision.name;
            definition.value = revision.definition;
          }
          properties.value = revision.properties;
        }
      } catch {
        loadError.value = 'Business term revision could not be loaded. Please try again.';
        return;
      }
    }

    try {
      const readableGlossaries = await listGlossaries();
      const glossaryCapabilities = await Promise.all(
        readableGlossaries.map(async (glossary) => ({
          glossary,
          capabilities: await getEffectiveCapabilities(
            isEdit.value ? 'glossary' : 'business_term',
            isEdit.value ? { resourceId: glossary.id } : { glossaryId: glossary.id },
          ),
        })),
      );
      glossaries.value = glossaryCapabilities
        .filter(({ glossary, capabilities }) =>
          isEdit.value
            ? capabilities.edit === true ||
              (isVirtualReference.value && glossary.id === glossaryId.value)
            : capabilities.create === true,
        )
        .map(({ glossary }) => glossary);
      if (!isEdit.value) {
        canEditOwner.value = glossaryCapabilities.some(
          ({ capabilities }) => capabilities.manage_ownership === true,
        );
      }
      if (!isEdit.value) {
        canManage.value = glossaries.value.length > 0 || readableGlossaries.length === 0;
        if (readableGlossaries.length > 0 && !canManage.value) {
          loadError.value = 'You do not have permission to create a business term.';
          return;
        }
      }
    } catch (caught) {
      glossaryError.value = caught instanceof Error ? caught.message : 'Unable to load glossaries.';
      if (!isEdit.value) canManage.value = true;
    }
    if (canEditOwner.value) {
      try {
        users.value = await getUserIdentities([
          term.value?.business_term_owner_id ?? props.currentUser.id,
        ]);
      } catch (caught) {
        ownerError.value =
          caught instanceof Error ? caught.message : 'Unable to load business term owners.';
      }
    }
    if (!canEditOwner.value) {
      const owner = term.value?.business_term_owner_id;
      if (owner && owner !== props.currentUser.id) {
        try {
          users.value = await getUserIdentities([owner]);
        } catch (caught) {
          ownerError.value =
            caught instanceof Error ? caught.message : 'Unable to load business term owner.';
        }
      } else users.value = [props.currentUser];
    }
    if (
      props.termId !== undefined &&
      !glossaries.value.some((glossary) => glossary.id === glossaryId.value)
    ) {
      glossaryId.value = null;
      parentId.value = null;
    }
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (!(await contributions.check())) return;
  // Recheck immediate publication against the chosen Glossary before creating any Term.
  if (!isEdit.value && status.value === 'published' && !contributions.capabilities.value?.publish) {
    saveError.value = 'You do not have permission to publish a business term in this glossary.';
    return;
  }
  if (
    saving.value ||
    logicalLinkSaving.value ||
    suggesting.value ||
    loading.value ||
    !canManage.value ||
    glossaryId.value === null ||
    ownerId.value === null
  )
    return;

  // A kind change cannot silently discard a draft representation at the previous semantic level.
  if (
    term.value &&
    kind.value !== term.value.kind &&
    logicalEditor.value &&
    !(await logicalEditor.value.confirmKindChange())
  )
    return;

  const content = {
    name: name.value.trim(),
    definition: definition.value.trim(),
    properties: properties.value.map((property) => ({
      name: property.name.trim(),
      value: property.value,
    })),
  };

  saving.value = true;
  saveError.value = '';
  try {
    if (term.value) {
      let saved = isVirtualReference.value
        ? await updateReferenceDefinition(term.value, { definition: content.definition })
        : await saveWorkingRevision(term.value, {
            ...content,
            kind: kind.value,
            change_reason: changeReason.value.trim() || null,
            parent_id: parentId.value,
            ...(canEditOwner.value ? { business_term_owner_id: ownerId.value } : {}),
          });
      if (
        !isVirtualReference.value &&
        canPublish.value &&
        status.value === 'published' &&
        saved.working_revision_id
      ) {
        saved = await publishWorkingRevision(saved, saved.working_revision_id);
      }
      term.value = saved;
      parentId.value = saved.parent_id;
      draftGuard.markSaved();
      emit('saved');
    } else {
      await createBusinessTerm({
        ...content,
        kind: kind.value,
        glossary_id: glossaryId.value,
        parent_id: parentId.value,
        status: status.value,
        business_term_owner_id: ownerId.value,
      });
      draftGuard.markSaved();
      emit('created');
    }
  } catch (caught) {
    saveError.value =
      caught instanceof ApiError && (caught.status === 412 || caught.status === 428)
        ? 'This business term was changed by someone else. Reload the page to see the latest version before saving again.'
        : caught instanceof Error
          ? caught.message
          : `Unable to ${isEdit.value ? 'save' : 'create'} business term.`;
  } finally {
    saving.value = false;
  }
}

async function suggestDefinition() {
  // Use the selected glossary's Data domain rather than the glossary's own description.
  const glossary = selectedGlossary.value;
  if (
    !agentAvailable.value ||
    loading.value ||
    saving.value ||
    logicalLinkSaving.value ||
    suggesting.value ||
    !glossary ||
    !name.value.trim()
  )
    return;
  // Use the author’s current draft, including edits that have yet to be saved.
  const existingDefinition = definition.value.trim();
  const controller = new AbortController();
  suggestionController = controller;
  suggesting.value = true;
  suggestionError.value = '';
  suggestionMessage.value = '';
  try {
    const domain = await getDomain(glossary.domain_id);
    if (controller.signal.aborted) return;
    const suggestion = await suggestBusinessTermDefinition(
      {
        glossary_id: glossary.id,
        name: name.value.trim(),
        domain_name: domain.name,
        domain_description: domain.description,
        existing_definition: existingDefinition || undefined,
      },
      controller.signal,
    );
    // The suggestion only fills the editable definition; publication still requires saving.
    if (controller.signal.aborted) return;
    definition.value = suggestion.definition;
    suggestionMessage.value = 'AI suggestion added. Review and edit the definition before saving.';
  } catch (caught) {
    if (!controller.signal.aborted) {
      suggestionError.value =
        caught instanceof Error
          ? caught.message
          : 'Unable to suggest a definition. Please try again.';
    }
  } finally {
    if (suggestionController === controller) {
      suggesting.value = false;
      suggestionController = null;
    }
  }
}

// Cancel pending work when navigation removes the editor.
onBeforeUnmount(() => suggestionController?.abort());
watch(() => [props.termId, props.initialGlossaryId, props.currentUser], load, { immediate: true });
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({
    glossaryId: glossaryId.value,
    parentId: parentId.value,
    kind: kind.value,
    name: name.value,
    definition: definition.value,
    status: status.value,
    ownerId: ownerId.value,
    properties: properties.value,
    changeReason: changeReason.value,
  }),
  { ready: () => !loading.value, busy: () => saving.value },
);
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess(
  () => kind.value,
  () => ({ resourceId: props.termId, glossaryId: glossaryId.value || undefined }),
);
watch(glossaryId, () => {
  // A different Glossary requires a fresh publication choice under its own governance.
  if (!isEdit.value) status.value = 'draft';
});
</script>

<template>
  <GlossaryEditorShell
    :class="{ 'business-term-editor--compact': isEdit }"
    :hero-family="isLayer ? 'business-layer' : 'business-term'"
    :hero-gradient="isLayer ? layerVisuals.background : undefined"
    composition-pattern="collection"
    :eyebrow="isEdit ? '' : kindLabel"
    :title="
      isVirtualReference
        ? 'Edit virtual reference'
        : `${isEdit ? 'Edit' : 'Create'} ${kindLabel.toLowerCase()}`
    "
    :description="
      isVirtualReference
        ? 'Update the definition for this virtual reference only. The original remains unchanged.'
        : isEdit
          ? ''
          : collectionContext
            ? 'Describe a business object or attribute in a shared Collection.'
            : 'Add a clear definition to one of the marketplace glossaries.'
    "
    title-id="business-term-editor-title"
    :breadcrumb-items="breadcrumbItems"
    :sidebar-variant="isEdit ? 'compact' : undefined"
    sidebar-label="Business term information and guidance"
    glossary-hero
    brand-message="One language. Shared understanding."
    :show-brand-statement="!isEdit"
    aria-labelledby="business-term-editor-title"
    :aria-busy="loading || saving || logicalLinkSaving"
  >
    <template v-if="businessLayer && !isEdit" #banner>
      <MarketplacePageHeader
        hero-family="business-layer"
        entity-emphasis="overview"
        embedded
        variant="banner"
        :title="`Create ${kindLabel.toLowerCase()}`"
        description="Describe a business object or attribute in a shared Collection."
        title-id="business-term-editor-title"
        :show-brand-statement="false"
      />
    </template>
    <template #leading>
      <EntityIcon
        class="business-term-editor-icon entity-hero-icon"
        :entity-type="kind"
        size="xl"
        variant="soft"
      />
    </template>

    <ContributionNotice :message="contributions.message.value" />
    <div v-if="loading" class="business-term-editor-state" role="status">
      {{ isEdit ? 'Loading business term...' : 'Loading glossaries...' }}
    </div>
    <div v-else-if="loadError" class="business-term-editor-state business-term-editor-state--error">
      <p role="alert">{{ loadError }}</p>
      <button class="secondary-button" type="button" @click="load">Retry</button>
    </div>
    <div
      v-else-if="!canManage"
      class="business-term-editor-state business-term-editor-state--error"
    >
      <p role="alert">Only the business term owner or an admin can edit this business term.</p>
      <button class="secondary-button" type="button" @click="draftGuard.run(() => emit('cancel'))">
        Back to business term
      </button>
    </div>
    <BusinessTermForm
      ref="termForm"
      v-else
      v-model:glossary-id="glossaryId"
      v-model:parent-id="parentId"
      v-model:kind="kind"
      :collection-context="collectionContext"
      v-model:name="name"
      v-model:definition="definition"
      v-model:status="status"
      v-model:owner-id="ownerId"
      v-model:properties="properties"
      v-model:change-reason="changeReason"
      :mode="isEdit ? 'edit' : 'create'"
      :term="term ?? undefined"
      :definition-only="isVirtualReference"
      :glossaries="glossaries"
      :users="users"
      :current-user="currentUser"
      :can-edit-owner="canEditOwner"
      :can-publish="isEdit ? canPublish : contributions.capabilities.value?.publish === true"
      :loading="loading"
      :saving="saving || logicalLinkSaving"
      :can-submit="!glossaryError && !ownerError && !suggesting"
      :suggesting="suggesting"
      :suggestion-error="suggestionError"
      :suggestion-message="suggestionMessage"
      :glossary-error="glossaryError"
      :owner-error="ownerError"
      :error="saveError"
      @submit="save"
      @suggest-definition="suggestDefinition"
    />
    <BusinessLogicalLinkEditor
      ref="logicalEditor"
      v-if="
        !loading &&
        !loadError &&
        canManage &&
        term &&
        (term.kind === 'business_object' || term.kind === 'business_attribute')
      "
      class="business-term-editor-relationships"
      :term="term"
      :disabled="isVirtualReference || saving || kind !== term.kind"
      @busy="logicalLinkSaving = $event"
    />
    <template #sidebar>
      <BusinessTermHelpCard />
      <!-- Revision context is read-only and stays alongside the editable fields. -->
      <section
        v-if="isEdit && term && !loading && !loadError && canManage"
        class="business-term-revision-card"
        aria-labelledby="business-term-additional-title"
      >
        <h2 id="business-term-additional-title">Additional information</h2>
        <dl>
          <div>
            <dt>Published version</dt>
            <dd>{{ term.published_revision_id ? term.version : 'Not published' }}</dd>
          </div>
          <div>
            <dt>Working draft</dt>
            <dd>
              {{ term.working_revision_id ? 'A draft is in progress' : 'No draft in progress' }}
            </dd>
          </div>
        </dl>
        <p v-if="term.published_revision_id">
          Readers see this version until a draft is published.
        </p>
      </section>
      <BusinessTermInformationCard v-if="isEdit && term" :term="term" />
    </template>

    <template #after-layout>
      <BusinessTermAssetsEditor
        v-if="
          !loading && !loadError && canManage && term?.kind === 'business_term' && !term.archived
        "
        :key="term.id"
        :term-id="term.id"
      />
      <TermRelationshipsSection
        v-if="!loading && !loadError && canManage && term"
        class="glossary-edit-card business-term-editor-relationships"
        :term="term"
        :can-edit="!isVirtualReference && canManage && !saving && !logicalLinkSaving"
        :show-revision-actions="false"
        compact
        @changed="term = $event"
      />
    </template>

    <template #actions>
      <footer
        v-if="!loading && !loadError && canManage"
        class="business-term-actions"
        :class="{ 'business-term-actions--edit': isEdit }"
      >
        <button
          type="button"
          class="secondary-button"
          :disabled="saving || logicalLinkSaving"
          @click="draftGuard.run(() => emit('cancel'))"
        >
          Cancel
        </button>
        <div class="business-term-actions__right">
          <button
            v-if="!isVirtualReference"
            type="button"
            class="secondary-button business-term-save-draft"
            :disabled="saving || logicalLinkSaving || suggesting || !!glossaryError || !!ownerError"
            @click="termForm?.saveAsDraft()"
          >
            Save as draft
          </button>
          <button
            type="button"
            class="save-button"
            :disabled="saving || logicalLinkSaving || suggesting || !!glossaryError || !!ownerError"
            @click="termForm?.submit()"
          >
            {{
              saving
                ? isEdit
                  ? 'Saving...'
                  : 'Creating...'
                : isEdit
                  ? 'Save changes'
                  : `Create ${kindLabel.toLowerCase()}`
            }}
            <MarketplaceIcon v-if="!saving" name="arrow" />
          </button>
        </div>
      </footer>
    </template>
  </GlossaryEditorShell>
</template>

<style scoped>
/* Shorten the edit header while retaining the shared breadcrumb and entity identity. */
.business-term-editor--compact :deep(.marketplace-page-frame__hero) {
  padding-block: var(--space-3);
}
.business-term-editor--compact :deep(.glossary-editor-sidebar) {
  gap: var(--space-3);
}
.business-term-editor--compact :deep(.business-term-sidebar-card) {
  padding: var(--space-4);
}
.business-term-editor--compact :deep(.business-term-sidebar-card h2) {
  margin-bottom: var(--space-2);
}
.business-term-editor-banner {
  /* Separate the full-width catalogue hero from the constrained authoring form. */
  margin-bottom: var(--layout-section-gap);
}
.business-term-editor-banner :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.business-term-editor-icon {
  display: grid;
  width: 64px;
  height: 64px;
  flex: 0 0 64px;
  place-items: center;
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.business-term-editor-icon :deep(.icon) {
  width: 30px;
  height: 30px;
}
.business-term-editor-state {
  display: flex;
  min-height: 12rem;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  text-align: center;
}
.business-term-editor-state--error [role='alert'] {
  color: var(--status-danger);
}
.business-term-editor-relationships {
  margin-top: var(--space-4);
}
.business-term-editor-state :deep(.secondary-button) {
  border: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.business-term-actions {
  position: sticky;
  z-index: 20;
  bottom: 0;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-4);
  margin-top: var(--space-4);
  padding: var(--space-4) 0;
  border-top: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-canvas) 94%, transparent);
  backdrop-filter: blur(8px);
}
.business-term-actions--edit {
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-block: var(--space-2);
}
.business-term-revision-card {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-revision-card h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-card-title);
}
.business-term-revision-card dl,
.business-term-revision-card dd {
  margin: 0;
}
.business-term-revision-card dl > div {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-1) var(--space-2);
  padding-block: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-small);
}
.business-term-revision-card p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.business-term-actions__right {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
}
.business-term-actions :deep(.secondary-button) {
  border: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.business-term-actions :deep(.secondary-button:hover:not(:disabled)) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.business-term-actions :deep(.business-term-save-draft) {
  border-color: var(--link-color);
  background: var(--bg-surface);
  color: var(--link-color);
}
.business-term-save-draft:hover:not(:disabled) {
  border-color: var(--link-hover);
  color: var(--link-hover);
}
.business-term-actions :deep(.business-term-save-draft:hover:not(:disabled)) {
  background: var(--bg-subtle);
}
.business-term-actions :deep(.save-button) {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
  cursor: pointer;
}
.business-term-actions :deep(.save-button:hover:not(:disabled)) {
  background: var(--action-bg-hover);
}
@media (max-width: 700px) {
  /* Keep the save controls together while allowing the footer to reflow on the smallest screens. */
  .business-term-actions--edit .business-term-actions__right {
    gap: var(--space-2);
  }
  .business-term-actions--edit button {
    padding-inline: var(--space-3);
  }
  .business-term-editor-icon {
    width: 52px;
    height: 52px;
    flex-basis: 52px;
  }
  .business-term-editor-icon :deep(.icon) {
    width: 24px;
    height: 24px;
  }
  .business-term-actions:not(.business-term-actions--edit) {
    align-items: stretch;
    flex-direction: column-reverse;
  }
  .business-term-actions:not(.business-term-actions--edit) .business-term-actions__right {
    flex-direction: column;
  }
  .business-term-actions:not(.business-term-actions--edit) button {
    width: 100%;
  }
}
</style>
