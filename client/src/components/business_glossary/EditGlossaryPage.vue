<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import type { Domain } from '../../services/domains';
import { listDomains } from '../../services/domains';
import type { User, UserIdentity } from '../../services/auth';
import { getUserIdentities } from '../../services/auth';
import { listBusinessTermsForGlossary } from '../../services/businessTerms';
import {
  getEffectiveCapabilities,
  getEffectiveCapabilitiesForDomains,
} from '../../services/authorization';
import {
  getGlossary,
  listGlossaries,
  updateGlossary,
  type Glossary,
} from '../../services/glossaries';
import DomainIconBadge from '../data_domain/DomainIconBadge.vue';
import GlossaryForm, { type GlossaryFormValue } from './GlossaryForm.vue';
import GlossaryEditorShell from './GlossaryEditorShell.vue';
import GlossaryGuidanceCard from './GlossaryGuidanceCard.vue';
import GlossaryRelatedLinks from './GlossaryRelatedLinks.vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

// Leaving this view cancels all remaining term catalogue pages.
const termReads = new AbortController();
onBeforeUnmount(() => termReads.abort());

const props = defineProps<{ glossaryId: number; currentUser: User; collectionContext?: boolean }>();
const emit = defineEmits<{ saved: []; cancel: [] }>();
const glossary = ref<Glossary | null>(null);
const domains = ref<Domain[]>([]);
const users = ref<UserIdentity[]>([]);
const parentGlossaries = ref<Glossary[]>([]);
const form = ref<GlossaryFormValue>({
  name: '',
  description: '',
  domain_id: 0,
  glossary_owner_id: 0,
  glossary_parent_id: null,
  status: 'public',
  allow_incoming_cross_glossary_relationships: false,
  allow_outgoing_cross_glossary_relationships: false,
});
const businessTermCount = ref<number | null>(null);
const loading = ref(true);
const loadError = ref('');
const saveError = ref('');
const saving = ref(false);

const canManage = ref(false);
const canEditOwner = ref(false);
const validDomain = computed(() =>
  domains.value.some((domain) => domain.id === form.value.domain_id),
);
const validOwner = computed(() => form.value.glossary_owner_id > 0);
const ownerName = computed(
  () =>
    users.value.find((user) => user.id === form.value.glossary_owner_id)?.username ??
    'Unknown user',
);
const statusLabel = computed(() => (form.value.status === 'public' ? 'Public' : 'Private'));
const parentOptions = computed(() =>
  parentGlossaries.value.filter((item) => item.id !== props.glossaryId),
);
const canSave = computed(
  () =>
    !loading.value &&
    !saving.value &&
    canManage.value &&
    !!form.value.name.trim() &&
    !!form.value.description.trim() &&
    validDomain.value &&
    validOwner.value,
);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  {
    label: props.collectionContext ? 'Collections' : 'Glossary',
    href: props.collectionContext ? '#business-layer' : '#glossary',
  },
  {
    label: glossary.value?.name ?? 'Glossary',
    href: glossary.value
      ? props.collectionContext
        ? `#business-layer/collections/${props.glossaryId}`
        : `#glossary/${props.glossaryId}`
      : undefined,
  },
  { label: 'Edit' },
]);

async function loadGlossary() {
  loading.value = true;
  loadError.value = '';
  canManage.value = false;
  canEditOwner.value = false;
  try {
    const [record, loadedDomains, loadedUsers, loadedGlossaries] = await Promise.all([
      getGlossary(props.glossaryId),
      listDomains(),
      getUserIdentities([props.currentUser.id]),
      listGlossaries().catch(() => []),
    ]);
    glossary.value = record;
    // Index domain metadata once while permissions arrive in bounded batches.
    const loadedDomainsById = new Map(loadedDomains.map((domain) => [domain.id, domain]));
    const [glossaryCapabilities, domainCapabilities] = await Promise.all([
      getEffectiveCapabilities('glossary', { resourceId: record.id }),
      getEffectiveCapabilitiesForDomains(
        'glossary',
        loadedDomains.map((domain) => domain.id),
      ).then((result) =>
        result.items.map((item) => ({
          id: item.resource_id,
          domain: loadedDomainsById.get(item.resource_id)!,
          capabilities: item.capabilities,
        })),
      ),
    ]);
    canManage.value = glossaryCapabilities.edit === true;
    canEditOwner.value = glossaryCapabilities.manage_ownership === true;
    domains.value = domainCapabilities
      .filter(({ capabilities }) => capabilities.create === true)
      .map(({ domain }) => domain);
    users.value = loadedUsers;
    if (record.glossary_owner_id && record.glossary_owner_id !== props.currentUser.id) {
      users.value.push(...(await getUserIdentities([record.glossary_owner_id])));
    }
    parentGlossaries.value = loadedGlossaries;
    form.value = {
      name: record.name,
      description: record.description,
      domain_id: record.domain_id,
      glossary_owner_id: record.glossary_owner_id,
      glossary_parent_id: record.glossary_parent_id ?? null,
      status: record.status ?? 'public',
      allow_incoming_cross_glossary_relationships:
        record.allow_incoming_cross_glossary_relationships ?? false,
      allow_outgoing_cross_glossary_relationships:
        record.allow_outgoing_cross_glossary_relationships ?? false,
    };
    // The sidebar counts the same kind of entries as the Collection or Glossary detail view.
    businessTermCount.value = await listBusinessTermsForGlossary(record.id, termReads.signal)
      .then(
        (terms) =>
          terms.filter((term) =>
            props.collectionContext
              ? (term.kind ?? 'business_term') !== 'business_term'
              : (term.kind ?? 'business_term') === 'business_term',
          ).length,
      )
      .catch(() => null);
  } catch {
    loadError.value = 'Glossary could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}

async function saveGlossary() {
  if (!(await contributions.check())) return;
  if (!canSave.value) return;
  saving.value = true;
  saveError.value = '';
  try {
    await updateGlossary(props.glossaryId, {
      ...form.value,
      name: form.value.name.trim(),
    });
    draftGuard.markSaved();
    emit('saved');
  } catch {
    saveError.value = 'Glossary could not be saved. Please try again.';
  } finally {
    saving.value = false;
  }
}

onMounted(loadGlossary);
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(() => form.value, {
  ready: () => !loading.value,
  busy: () => saving.value,
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess(
  () => (glossary.value?.is_collection ? 'collection' : 'glossary'),
  () => ({ resourceId: props.glossaryId, domainId: form.value.domain_id || undefined }),
);
</script>

<template>
  <GlossaryEditorShell
    hero-family="glossary"
    composition-pattern="collection"
    :eyebrow="collectionContext ? 'Edit Collection' : 'Edit glossary'"
    :title="glossary?.name ?? 'Glossary'"
    :description="
      collectionContext
        ? 'Update the details and ownership of this Collection.'
        : 'Update the details and ownership of this glossary.'
    "
    title-id="glossary-edit-title"
    :breadcrumb-items="breadcrumbItems"
    :sidebar-label="
      collectionContext ? 'Collection information and links' : 'Glossary information and links'
    "
  >
    <ContributionNotice :message="contributions.message.value" />
    <div v-if="loading" class="glossary-edit-state" role="status">Loading glossary...</div>
    <div v-else-if="loadError" class="glossary-edit-state glossary-edit-state--error">
      <p role="alert">{{ loadError }}</p>
      <button class="secondary-button" type="button" @click="loadGlossary">Retry</button>
    </div>
    <div v-else-if="!canManage" class="glossary-edit-state glossary-edit-state--error">
      <p role="alert">
        {{
          collectionContext
            ? 'Only the Collection owner or an admin can edit this Collection.'
            : 'Only the glossary owner or an admin can edit this glossary.'
        }}
      </p>
      <button class="secondary-button" type="button" @click="draftGuard.run(() => emit('cancel'))">
        {{ collectionContext ? 'Back to Collection' : 'Back to glossary' }}
      </button>
    </div>
    <GlossaryForm
      v-else
      v-model="form"
      :collection-context="collectionContext"
      :domains="domains"
      :users="users"
      :parent-options="parentOptions"
      :current-user="currentUser"
      :can-edit-owner="canEditOwner"
      :can-submit="canSave && contributions.allowed.value"
      :saving="saving"
      :loading="false"
      :error="saveError"
      mode="edit"
      description-required
      @submit="saveGlossary"
      @cancel="draftGuard.run(() => emit('cancel'))"
      @retry="loadGlossary"
    />

    <template #sidebar v-if="!loading && !loadError && canManage">
      <section class="glossary-information-card" aria-labelledby="glossary-information-title">
        <h2 id="glossary-information-title">
          {{ collectionContext ? 'Collection information' : 'Glossary information' }}
        </h2>
        <ul>
          <li>
            <DomainIconBadge
              :icon="domains.find((domain) => domain.id === form.domain_id)?.icon"
              size="small"
            />
            <span>Domain</span>
            <strong>{{
              domains.find((domain) => domain.id === form.domain_id)?.name ?? 'Unknown domain'
            }}</strong>
          </li>
          <li>
            <InitialsAvatar :name="ownerName" size="small" />
            <span>Owner</span>
            <strong>{{ ownerName }}</strong>
          </li>
          <li>
            <MarketplaceIcon name="check" />
            <span>Status</span>
            <span class="glossary-status-badge">{{ statusLabel }}</span>
          </li>
          <li v-if="businessTermCount !== null">
            <EntityIcon entity-type="glossary" size="sm" />
            <span>{{ collectionContext ? 'Objects & attributes' : 'Business terms' }}</span>
            <strong>{{ businessTermCount }}</strong>
          </li>
        </ul>
      </section>
      <GlossaryGuidanceCard
        title="A shared language creates clarity"
        :description="`Organised business terms help people and applications understand data consistently across ${branding.organization_short_name}.`"
        link-label="Learn more"
      />
      <!-- Collection context changes the return destination while retaining shared governance links. -->
      <GlossaryRelatedLinks
        :links="
          collectionContext
            ? [
                { label: 'Back to Collection', href: `#business-layer/collections/${glossaryId}` },
                { label: 'View domains', href: '#domains' },
              ]
            : undefined
        "
      />
    </template>
  </GlossaryEditorShell>
</template>

<style scoped>
.glossary-edit-state {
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
.glossary-edit-state--error [role='alert'] {
  color: var(--status-danger);
}
.glossary-information-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.glossary-information-card h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.35;
  font-weight: var(--font-weight-semibold);
}
.glossary-information-card ul {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}
.glossary-information-card li {
  display: grid;
  min-height: 38px;
  grid-template-columns: 36px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.glossary-information-card li > :deep(.icon) {
  width: 18px;
  height: 18px;
  justify-self: center;
  color: var(--link-color);
}
.glossary-information-card li > :deep(.domain-icon-badge) {
  grid-column: 1;
  grid-row: 1;
}
.glossary-information-card strong {
  max-width: 10rem;
  overflow: hidden;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  text-align: right;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.glossary-status-badge {
  display: inline-flex;
  min-height: 26px;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-hover);
  font-size: var(--font-size-badge);
  font-weight: 600;
}

@media (max-width: 700px) {
  .glossary-information-card {
    padding: var(--space-4);
  }
}
</style>
