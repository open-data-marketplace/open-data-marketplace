<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { branding } from '../../services/branding';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, onMounted, ref } from 'vue';
import type { User, UserIdentity } from '../../services/auth';
import { getUserIdentities } from '../../services/auth';
import type { Domain } from '../../services/domains';
import { listDomains } from '../../services/domains';
import { listGlossaries, createGlossary } from '../../services/glossaries';
import type { Glossary } from '../../services/glossaries';
import { getEffectiveCapabilitiesForDomains } from '../../services/authorization';
import GlossaryEditorShell from './GlossaryEditorShell.vue';
import GlossaryForm, { type GlossaryFormValue } from './GlossaryForm.vue';
import GlossaryGuidanceCard from './GlossaryGuidanceCard.vue';
import GlossaryRelatedLinks from './GlossaryRelatedLinks.vue';
import EntityIcon from '../shared/EntityIcon.vue';

const props = defineProps<{ currentUser: User; collectionContext?: boolean }>();
const emit = defineEmits<{ created: []; cancel: [] }>();
const form = ref<GlossaryFormValue>({
  is_collection: props.collectionContext === true,
  name: '',
  description: '',
  domain_id: 0,
  glossary_owner_id: props.currentUser.id,
  glossary_parent_id: null,
  status: 'public',
  allow_incoming_cross_glossary_relationships: false,
  allow_outgoing_cross_glossary_relationships: false,
});
const domains = ref<Domain[]>([]);
const users = ref<UserIdentity[]>([]);
const glossaries = ref<Glossary[]>([]);
const loading = ref(true);
const choicesError = ref('');
const error = ref('');
const saving = ref(false);
const canEditOwner = ref(false);
const parentOptions = computed(() => glossaries.value);
const canSave = computed(
  () =>
    !saving.value &&
    !loading.value &&
    !choicesError.value &&
    !!form.value.name.trim() &&
    domains.value.some((domain) => domain.id === form.value.domain_id) &&
    form.value.glossary_owner_id > 0,
);
const breadcrumbItems = [
  { label: 'Home', href: '#discover' },
  {
    label: props.collectionContext ? 'Collections' : 'Glossary',
    href: props.collectionContext ? '#business-layer' : '#glossary',
  },
  { label: 'Create' },
];

async function loadChoices() {
  loading.value = true;
  choicesError.value = '';
  canEditOwner.value = false;
  try {
    const [loadedDomains, loadedUsers, loadedGlossaries] = await Promise.all([
      listDomains(),
      getUserIdentities([props.currentUser.id]),
      listGlossaries().catch(() => []),
    ]);
    // Index domain metadata once while permissions arrive in bounded batches.
    const loadedDomainsById = new Map(loadedDomains.map((domain) => [domain.id, domain]));
    const domainCapabilities = await getEffectiveCapabilitiesForDomains(
      props.collectionContext ? 'collection' : 'glossary',
      loadedDomains.map((domain) => domain.id),
    ).then((result) =>
      result.items.map((item) => ({
        id: item.resource_id,
        domain: loadedDomainsById.get(item.resource_id)!,
        capabilities: item.capabilities,
      })),
    );
    domains.value = domainCapabilities
      .filter(({ capabilities }) => capabilities.create === true)
      .map(({ domain }) => domain);
    canEditOwner.value = domainCapabilities.some(
      ({ capabilities }) => capabilities.manage_ownership === true,
    );
    if (loadedDomains.length > 0 && !domains.value.length) {
      choicesError.value = `You do not have permission to create a ${props.collectionContext ? 'Collection' : 'glossary'} in any domain.`;
    }
    users.value = loadedUsers;
    glossaries.value = loadedGlossaries;
  } catch (caught) {
    choicesError.value =
      caught instanceof Error
        ? caught.message
        : `Unable to load domains, users and ${props.collectionContext ? 'Collections' : 'glossaries'}.`;
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (!(await contributions.check())) return;
  if (!canSave.value) return;
  saving.value = true;
  error.value = '';
  try {
    await createGlossary(form.value);
    draftGuard.markSaved();
    emit('created');
  } catch (caught) {
    error.value =
      caught instanceof Error
        ? caught.message
        : `Unable to create ${props.collectionContext ? 'Collection' : 'glossary'}.`;
  } finally {
    saving.value = false;
  }
}

onMounted(loadChoices);
// These editors replace their overview in place; the parent link closes that workflow without saving.
function navigateBreadcrumb(destination: string, event: MouseEvent) {
  if (destination === window.location.hash) {
    event.preventDefault();
    void draftGuard.run(() => emit('cancel'));
  }
}
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(() => form.value, {
  ready: () => !loading.value,
  busy: () => saving.value,
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess(
  () => (props.collectionContext ? 'collection' : 'glossary'),
  () => ({ domainId: form.value.domain_id || undefined }),
);
</script>

<template>
  <GlossaryEditorShell
    :hero-family="collectionContext ? 'business-layer' : 'glossary'"
    composition-pattern="collection"
    :eyebrow="collectionContext ? 'Create Collection' : 'Create glossary'"
    :title="collectionContext ? 'Create a new Collection' : 'Create a new glossary'"
    :description="
      collectionContext
        ? 'Organise business objects and attributes in a shared Collection.'
        : `Create a glossary to organise related business terms and establish a shared language across ${branding.organization_short_name}.`
    "
    title-id="create-glossary-title"
    :breadcrumb-items="breadcrumbItems"
    @breadcrumb-navigate="navigateBreadcrumb"
    :sidebar-label="
      collectionContext ? 'Collection guidance and links' : 'Glossary guidance and links'
    "
  >
    <!-- Collections retain the green Business layer identity throughout creation. -->
    <template #leading>
      <EntityIcon
        class="glossary-editor-icon entity-hero-icon"
        :entity-type="collectionContext ? 'business_layer' : 'glossary'"
        size="xl"
        variant="soft"
      />
    </template>
    <ContributionNotice :message="contributions.message.value" />
    <GlossaryForm
      v-model="form"
      :collection-context="collectionContext"
      :domains="domains"
      :users="users"
      :parent-options="parentOptions"
      :current-user="currentUser"
      :can-edit-owner="canEditOwner"
      :can-submit="canSave && contributions.allowed.value"
      :saving="saving"
      :loading="loading"
      :choices-error="choicesError"
      :error="error"
      mode="create"
      :description-required="false"
      @submit="save"
      @cancel="draftGuard.run(() => emit('cancel'))"
      @retry="loadChoices"
    />

    <template #sidebar>
      <GlossaryGuidanceCard
        title="Build a shared language"
        :label="collectionContext ? 'Collection guidance' : 'Glossary guidance'"
        :description="`A well-structured ${collectionContext ? 'Collection' : 'glossary'} helps people and applications understand and reuse business terminology consistently across ${branding.organization_short_name}.`"
        :link-label="collectionContext ? 'Browse Collections' : 'Browse glossaries'"
        :href="collectionContext ? '#business-layer' : '#glossary'"
      />
      <GlossaryRelatedLinks
        :links="
          collectionContext
            ? [
                { label: 'Back to Collections', href: '#business-layer' },
                { label: 'View domains', href: '#domains' },
              ]
            : undefined
        "
      />
    </template>
  </GlossaryEditorShell>
</template>
