<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { anonymousVisitor } from '../../services/accessState';
import { request } from '../../services/auth';
import MarketplaceInformationCard from '../shared/MarketplaceInformationCard.vue';
import CommentsSection from '../comments/CommentsSection.vue';
import TagsCard from '../tags/TagsCard.vue';
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { getBusinessExplorer } from '../../services/dataExplorer';
const DataExplorer = defineAsyncComponent(() => import('../explorer/DataExplorer.vue'));
import { getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import {
  archiveBusinessTerm,
  getBusinessTerm,
  getPublishedRevision,
  invalidateTermRevisionComparisons,
  listTermRevisions,
  restoreBusinessTerm,
  type BusinessTerm,
  type TermProperty,
  type TermRevisionSummary,
} from '../../services/businessTerms';
import { getDomain, type Domain } from '../../services/domains';
import { getGlossary, type Glossary } from '../../services/glossaries';
import { getEffectiveCapabilities } from '../../services/authorization';
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities';
import BusinessTermInformationCard from './BusinessTermInformationCard.vue';
import BusinessTermOverviewDetails from './BusinessTermOverviewDetails.vue';
import LinkedTermAssetsCard from './LinkedTermAssetsCard.vue';
import BusinessTermStatusBadge from './BusinessTermStatusBadge.vue';
import BusinessTermHero from './BusinessTermHero.vue';
import BusinessDefinitionPanel from './BusinessDefinitionPanel.vue';
import BusinessReferenceInformationCard from './BusinessReferenceInformationCard.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import { ArrowRight, Box, ChevronDown, Info, Lightbulb, List, Package } from '@lucide/vue';
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue';
import IssueReportConfirmation from '../data_issues/IssueReportConfirmation.vue';
import type { IssueDetail } from '../../services/dataIssues';
import BusinessTermRevisionHistory from './BusinessTermRevisionHistory.vue';
import DomainIconBadge from '../data_domain/DomainIconBadge.vue';
import type { TermRelationship } from '../../services/relationships';
import RelationshipCriticalityBadge from '../relationship/RelationshipCriticalityBadge.vue';
import TermRelationshipsSection from '../relationship/TermRelationshipsSection.vue';
import UserLink from '../shared/UserLink.vue';
import {
  getReferenceAvailability,
  removeBusinessReference,
  type BusinessReferenceTarget,
} from '../../services/businessReferences';
const VirtualReferenceDialog = defineAsyncComponent(() => import('./VirtualReferenceDialog.vue'));

const props = defineProps<{ termId: number; currentUser?: User; explorer?: boolean }>();
const emit = defineEmits<{ edit: [termId: number] }>();
const term = ref<BusinessTerm | null>(null);
const overviewRelationships = ref<{ termId: number; rows: TermRelationship[] } | null>(null);

// Show published contexts where this term is the target, with critical relationships first.
const incomingContexts = computed(() => {
  const snapshot = overviewRelationships.value;
  if (!snapshot || snapshot.termId !== term.value?.id) return [];
  return snapshot.rows
    .filter((row) => row.state === 'published' && row.object_term_id === snapshot.termId)
    .sort((a, b) => Number(b.is_critical) - Number(a.is_critical));
});
const glossary = ref<Glossary | null>(null);
const domain = ref<Domain | null>(null);
const users = ref<UserIdentity[]>([]);
const properties = ref<TermProperty[]>([]);
const revisions = ref<TermRevisionSummary[]>([]);
const revisionsError = ref('');
const archiveError = ref('');
const archiving = ref(false);
const loading = ref(true);
const error = ref('');
const glossaryError = ref('');
const domainError = ref('');
const usersError = ref('');
const termCapabilities = ref<EffectiveCapabilities | null>(null);
const authorizationError = ref('');
const canCreateReference = ref(false);
const referenceOpen = ref(false);
const referenceError = ref('');
const referenceNotice = ref('');
const createdReferenceId = ref<number | null>(null);
const removeOpen = ref(false);
const removing = ref(false);
const removeError = ref('');
const isReference = computed(() => term.value?.referenced_business_concept_id != null);
// Objects and Attributes share the Collection overview, including virtual references.
const isBusinessConcept = computed(
  () => term.value?.kind === 'business_object' || term.value?.kind === 'business_attribute',
);
const isStandardTerm = computed(() => term.value?.kind === 'business_term' && !isReference.value);
const usageRows = computed(() => {
  const usage = term.value?.overview?.usage;
  return usage
    ? [
        { label: 'Used in business objects', count: usage.business_object_count, icon: Box },
        { label: 'Used in business attributes', count: usage.business_attribute_count, icon: List },
        { label: 'Linked to data products', count: usage.data_product_count, icon: Package },
        { label: 'Used in use cases', count: usage.use_case_count, icon: Lightbulb },
      ]
    : [];
});
const canRemoveReference = computed(() => termCapabilities.value?.edit === true);

async function loadReferenceAvailability(current: BusinessTerm, currentRequest: number) {
  // Source edit rights are not required: destination governance decides whether an import is possible.
  if (
    !props.currentUser ||
    props.currentUser.is_disabled ||
    anonymousVisitor.value ||
    !current.kind ||
    current.kind === 'business_term' ||
    current.is_imported ||
    current.archived
  )
    return;
  try {
    const available = await getReferenceAvailability(current.id);
    if (currentRequest === requestId)
      canCreateReference.value = available.can_create_virtual_reference;
  } catch {
    if (currentRequest === requestId)
      referenceError.value =
        'Virtual reference availability could not be verified. Reload the page to retry.';
  }
}
async function referenceCreated(reference: BusinessTerm, target: BusinessReferenceTarget) {
  // Readers and destination lists are uncached; refresh source state and availability after creation.
  referenceOpen.value = false;
  const sourceId = props.termId;
  await loadTerm();
  if (props.termId !== sourceId) return;
  referenceNotice.value = `Virtual reference created in ${target.name}.`;
  createdReferenceId.value = reference.id;
  await nextTick();
  if (props.termId === sourceId) {
    const page = document
      .getElementById('business-term-detail-title')
      ?.closest('.business-term-page');
    (
      page?.querySelector<HTMLElement>('.actions-trigger') ??
      page?.querySelector<HTMLElement>('.tag-notice a')
    )?.focus();
  }
}
// Enabled members may report a definition concern without gaining edit or archive authority.
const canReport = computed(
  () =>
    !!props.currentUser &&
    !props.currentUser.is_disabled &&
    !anonymousVisitor.value &&
    issueContributions.allowed.value,
);
const reportOpen = ref(false);
const issueConfirmation = ref<Pick<IssueDetail, 'reference' | 'data_domain'> | null>(null);
function issueReported(issue: IssueDetail) {
  // Confirm the issue reference and the Data Domain responsible for triage.
  reportOpen.value = false;
  issueConfirmation.value = issue;
}
let requestId = 0;

const termOwner = computed(
  () => users.value.find((user) => user.id === term.value?.business_term_owner_id) ?? null,
);
const glossaryOwner = computed(
  () => users.value.find((user) => user.id === glossary.value?.glossary_owner_id) ?? null,
);
const ownerName = (user: UserIdentity | null) =>
  user ? [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username : '';
const canEdit = computed(() => termCapabilities.value?.edit === true);
const canArchive = computed(() =>
  term.value?.archived
    ? termCapabilities.value?.restore === true
    : termCapabilities.value?.archive === true,
);
const canManageRelationships = computed(
  () => termCapabilities.value?.manage_relationships === true,
);
async function decideRemoval(accepted: boolean) {
  // Removal targets only this local identity and keeps dependency conflicts visible.
  removeOpen.value = false;
  const current = term.value;
  if (!accepted || !current || removing.value) {
    await nextTick();
    document.querySelector<HTMLElement>('.business-term-page .actions-trigger')?.focus();
    return;
  }
  const generation = requestId;
  removing.value = true;
  removeError.value = '';
  try {
    await removeBusinessReference(current);
    if (generation === requestId)
      window.location.hash = `business-layer/collections/${current.glossary_id}`;
  } catch (caught) {
    if (generation === requestId)
      removeError.value =
        caught instanceof Error ? caught.message : 'The reference could not be removed.';
  } finally {
    if (generation === requestId) {
      removing.value = false;
      await nextTick();
      document.querySelector<HTMLElement>('.business-term-page .actions-trigger')?.focus();
    }
  }
}

async function loadRevisions(current: BusinessTerm, currentRequest: number) {
  if (anonymousVisitor.value) {
    properties.value = await request(`/business-terms/${current.id}/properties`, 'GET');
    return;
  }
  // Keep published properties and history attached to the term currently being viewed.
  const [propertiesResult, revisionsResult] = await Promise.allSettled([
    current.published_revision_id ? getPublishedRevision(current.id) : Promise.resolve(null),
    listTermRevisions(current.id),
  ]);
  if (currentRequest !== requestId) return;
  if (propertiesResult.status === 'fulfilled')
    properties.value = propertiesResult.value?.properties ?? [];
  if (revisionsResult.status === 'fulfilled') {
    revisions.value = revisionsResult.value;
  } else {
    revisionsError.value = 'Revision history could not be loaded.';
  }
}

async function toggleArchive() {
  // An archive decision belongs to this term even if navigation finishes before it does.
  if (!term.value || archiving.value) return;
  const currentRequest = requestId;
  const currentTerm = term.value;
  archiving.value = true;
  archiveError.value = '';
  try {
    const updated = currentTerm.archived
      ? await restoreBusinessTerm(currentTerm)
      : await archiveBusinessTerm(currentTerm);
    if (currentRequest === requestId) {
      if (
        currentTerm.kind === 'business_term' &&
        currentTerm.referenced_business_concept_id == null
      ) {
        await loadTerm();
        return;
      }
      term.value = updated;
      canCreateReference.value = false;
      referenceError.value = '';
      void loadReferenceAvailability(updated, currentRequest);
    }
  } catch (caught) {
    if (currentRequest === requestId)
      archiveError.value =
        caught instanceof Error ? caught.message : 'Unable to update the business term.';
  } finally {
    if (currentRequest === requestId) archiving.value = false;
  }
}

async function loadTerm() {
  // Invalidate every older load before clearing the previous term's context.
  const currentRequest = ++requestId;
  // Revisions may have been edited or published elsewhere since the last visit.
  invalidateTermRevisionComparisons(props.termId);
  loading.value = true;
  error.value = '';
  glossaryError.value = '';
  domainError.value = '';
  usersError.value = '';
  authorizationError.value = '';
  termCapabilities.value = null;
  term.value = null;
  properties.value = [];
  revisions.value = [];
  revisionsError.value = '';
  archiveError.value = '';
  archiving.value = false;
  reportOpen.value = false;
  referenceOpen.value = false;
  canCreateReference.value = false;
  referenceError.value = '';
  referenceNotice.value = '';
  createdReferenceId.value = null;
  issueConfirmation.value = null;
  removeOpen.value = false;
  removeError.value = '';
  removing.value = false;
  glossary.value = null;
  domain.value = null;
  users.value = [];

  let currentTerm: BusinessTerm;
  try {
    currentTerm = await getBusinessTerm(props.termId);
    if (currentRequest !== requestId) return;
    term.value = currentTerm;
  } catch {
    if (currentRequest !== requestId) return;
    error.value = 'Business term could not be loaded. Please try again.';
    loading.value = false;
    return;
  }
  // Resolve permissions for the captured term, never for mutable shared page state.
  void loadReferenceAvailability(currentTerm, currentRequest);
  try {
    const capabilities = await getEffectiveCapabilities('business_term', {
      resourceId: currentTerm.id,
    });
    if (currentRequest !== requestId) return;
    termCapabilities.value = capabilities;
  } catch {
    if (currentRequest !== requestId) return;
    authorizationError.value = 'Governance permissions could not be verified.';
  }

  // Context and background history share the same navigation lifetime as the term.
  void loadRevisions(currentTerm, currentRequest);
  const glossaryRequest = getGlossary(currentTerm.glossary_id);
  const [glossaryResult, usersResult] = await Promise.allSettled([
    glossaryRequest,
    glossaryRequest
      .catch(() => null)
      .then((record) =>
        getUserIdentities([currentTerm.business_term_owner_id, record?.glossary_owner_id]),
      ),
  ]);
  if (currentRequest !== requestId) return;
  if (glossaryResult.status === 'fulfilled') {
    glossary.value = glossaryResult.value;
  } else {
    glossaryError.value = 'Glossary information could not be loaded.';
  }
  if (usersResult.status === 'fulfilled') {
    users.value = usersResult.value;
  } else {
    usersError.value = 'Owner information could not be loaded.';
  }
  if (glossaryResult.status === 'fulfilled') {
    try {
      const loadedDomain = await getDomain(glossaryResult.value.domain_id);
      if (currentRequest !== requestId) return;
      domain.value = loadedDomain;
    } catch {
      if (currentRequest !== requestId) return;
      domainError.value = 'Domain information could not be loaded.';
    }
  }
  loading.value = false;
}

watch(() => props.termId, loadTerm, { immediate: true });
onBeforeUnmount(() => {
  // Leaving the page also invalidates background history and archive responses.
  requestId += 1;
});
// Reporting follows Quality & remediation even when this record belongs to another subject group.
const issueContributions = useContributionAccess(
  'data_issue',
  () => ({ domainId: glossary.value?.domain_id }),
  'create',
  () => !!glossary.value,
);
// Keep draft visibility and wording tied to the same revision and edit permissions.
const workingDraftNotice = computed(() => {
  if (!canEdit.value || !term.value?.working_revision_id || isReference.value) return '';
  const qualifier = term.value.published_revision_id
    ? ''
    : ' (this term has not been published yet)';
  return `A working draft exists. The definition shown here is the published version${qualifier}.`;
});
</script>

<template>
  <BusinessTermHero
    :term="term"
    :glossary="glossary"
    :loading="loading"
    :can-edit="canEdit"
    :can-archive="canArchive"
    :can-report="canReport"
    :can-create-reference="canCreateReference && !!glossary && !loading"
    :can-remove-reference="canRemoveReference"
    :removing="removing"
    :archiving="archiving"
    :active-tab="explorer ? 'explorer' : 'overview'"
    :full-width="explorer"
    :concept-overview="isBusinessConcept && !explorer"
    title-id="business-term-detail-title"
    sidebar-label="Business term information and context"
    @edit="emit('edit', $event)"
    @toggle-archive="toggleArchive"
    @remove-reference="removeOpen = true"
    @report="reportOpen = true"
    @create-reference="referenceOpen = true"
  >
    <p v-if="referenceError" role="alert">{{ referenceError }}</p>
    <p v-if="removeError" class="business-term-context-error" role="alert">{{ removeError }}</p>
    <p v-if="referenceNotice" class="tag-notice" role="status">
      {{ referenceNotice }}
      <a :href="`#business-terms/${createdReferenceId}`">View virtual reference</a>
    </p>
    <VirtualReferenceDialog
      v-if="referenceOpen && term && glossary"
      :key="term.id"
      :term="term"
      :glossary="glossary"
      :domain-name="domain?.name"
      @close="referenceOpen = false"
      @created="referenceCreated"
    />
    <div v-if="loading" class="business-term-detail-state" role="status">
      Loading business term...
    </div>
    <div
      v-else-if="error || !term"
      class="business-term-detail-state business-term-detail-state--error"
    >
      <p role="alert">
        {{ error || 'Business term could not be found.' }}
      </p>
      <button class="secondary-button" type="button" @click="loadTerm">Retry</button>
      <a :href="glossary ? `#glossary/${glossary.id}` : '#glossary'">Back to glossaries</a>
    </div>
    <DataExplorer
      v-else-if="explorer && term && term.kind !== 'business_term'"
      :key="term.id"
      :root-id="term.id"
      :adapter="getBusinessExplorer"
      reference-lineage
    />
    <div
      v-else
      class="business-term-content"
      :class="{
        'business-term-content--overview': isStandardTerm,
        'business-term-content--concept': isBusinessConcept,
      }"
    >
      <div
        :class="
          isBusinessConcept ? 'business-concept-summary' : 'business-concept-summary--ungrouped'
        "
      >
        <!-- Read the definition, catalogue context and draft status as one overview. -->
        <div :class="{ 'business-term-overview-card': isStandardTerm }">
          <MarketplaceInformationCard
            class="business-term-content-card business-term-definition"
            :class="{ 'business-term-definition--reference': isReference }"
            title="Definition"
            title-id="business-term-definition-title"
          >
            <template v-if="isReference">
              <p id="business-reference-explanation" class="business-reference-explanation">
                <Info aria-hidden="true" /><span
                  ><strong>This is a virtual reference.</strong> The original definition is managed
                  in the source Collection. A local definition can be provided to add
                  domain-specific context.</span
                >
              </p>
              <div
                v-if="term.authoritative_concept && term.local_context"
                class="business-term-definition-comparison"
                aria-describedby="business-reference-explanation"
              >
                <BusinessDefinitionPanel
                  :definition="term.authoritative_concept.definition"
                  :collection="term.authoritative_concept.collection"
                  :domain="term.authoritative_concept.data_domain"
                  :owner="term.authoritative_concept.owner"
                  :version="term.authoritative_concept.published_version"
                  :status="term.authoritative_concept.status"
                  :source-id="term.authoritative_concept.id"
                />
                <BusinessDefinitionPanel
                  local
                  :definition="term.reference_definition"
                  :collection="term.local_context.collection"
                  :domain="term.local_context.data_domain"
                  :owner="term.local_context.collection_owner"
                  ><template #action
                    ><button
                      v-if="canEdit && !term.archived"
                      class="business-local-definition-edit"
                      type="button"
                      @click="emit('edit', term.id)"
                    >
                      {{
                        term.reference_definition?.trim()
                          ? 'Edit local definition'
                          : 'Add local definition'
                      }}
                    </button></template
                  ></BusinessDefinitionPanel
                >
              </div>
              <p v-else class="business-term-context-error" role="alert">
                Reference origin information is unavailable. Reload the page to retry.
              </p>
            </template>
            <p v-else>{{ term.definition }}</p>
          </MarketplaceInformationCard>
          <BusinessTermOverviewDetails
            v-if="isStandardTerm && term.overview"
            :term="term"
            :overview="term.overview"
          />
          <p v-else-if="isStandardTerm" class="business-term-context-error" role="alert">
            Business Term overview information is unavailable. Reload the page to retry.
          </p>
          <p
            v-if="isStandardTerm && workingDraftNotice"
            class="business-term-notice business-term-overview-draft"
            role="status"
          >
            {{ workingDraftNotice }}
          </p>
        </div>
        <LinkedTermAssetsCard v-if="isStandardTerm" :key="term.id" :term-id="term.id" />
        <section
          v-if="isStandardTerm && incomingContexts.length"
          class="business-term-content-card business-term-criticality"
          aria-labelledby="business-term-criticality-title"
        >
          <header>
            <h2 id="business-term-criticality-title">Criticality by relationship</h2>
            <a :href="`#business-terms/${term.id}/relationships`">
              View relationships <ArrowRight aria-hidden="true" />
            </a>
          </header>
          <ul>
            <li v-for="context in incomingContexts.slice(0, 3)" :key="context.id">
              <span
                ><strong>{{ context.subject_name }}</strong> {{ context.type_label }}
                {{ context.object_name }}</span
              >
              <RelationshipCriticalityBadge
                :critical="context.is_critical"
                neutral-label="Not designated critical"
              />
            </li>
          </ul>
        </section>
        <section
          v-if="!isStandardTerm"
          class="business-term-content-card business-concept-facts"
          aria-labelledby="business-term-details-title"
        >
          <h2 id="business-term-details-title">Details</h2>
          <dl class="business-term-details-grid">
            <div class="business-term-detail-item">
              <dt>Type</dt>
              <dd>
                {{
                  term.kind === 'business_object'
                    ? 'Business object'
                    : term.kind === 'business_attribute'
                      ? 'Business attribute'
                      : 'Business term'
                }}
              </dd>
            </div>
            <div class="business-term-detail-item">
              <dt>{{ term.kind && term.kind !== 'business_term' ? 'Collection' : 'Glossary' }}</dt>
              <dd>
                <a
                  v-if="glossary"
                  :href="
                    term.kind && term.kind !== 'business_term'
                      ? `#business-layer/collections/${glossary.id}`
                      : `#glossary/${glossary.id}`
                  "
                  >{{ glossary.name }}</a
                >
                <span v-else>Unavailable</span>
              </dd>
            </div>
            <div class="business-term-detail-item">
              <dt>{{ isReference ? 'Authoritative owner' : 'Business owner' }}</dt>
              <dd v-if="termOwner" class="business-term-person">
                <UserLink
                  :user-id="termOwner.id"
                  :display-name="ownerName(termOwner)"
                  show-avatar
                />
              </dd>
              <dd v-else-if="usersError" class="business-term-context-error">
                {{ usersError }}
              </dd>
              <dd v-else>Unavailable</dd>
            </div>
            <div class="business-term-detail-item">
              <dt>{{ isReference ? 'Authoritative status' : 'Status' }}</dt>
              <dd><BusinessTermStatusBadge :status="term.status" /></dd>
            </div>
            <!-- Publication metadata belongs with the term's other factual details. -->
            <div v-if="term.version !== undefined" class="business-term-detail-item">
              <dt>Published version</dt>
              <dd>{{ term.published_revision_id ? term.version : 'Not published' }}</dd>
            </div>
            <div class="business-term-detail-item">
              <dt>Archived</dt>
              <dd>{{ term.archived ? 'Yes' : 'No' }}</dd>
            </div>
          </dl>
          <p v-if="glossaryError" class="business-term-context-error" role="status">
            {{ glossaryError }}
          </p>
        </section>

        <p
          v-if="term.archived"
          class="business-term-content-card business-term-notice"
          role="status"
        >
          This business term is archived. Its revision history is kept.
        </p>
        <p v-if="archiveError" class="business-term-context-error" role="alert">
          {{ archiveError }}
        </p>
        <p v-if="authorizationError" class="business-term-context-error" role="alert">
          {{ authorizationError }}
        </p>
        <p
          v-if="!isStandardTerm && workingDraftNotice"
          class="business-term-content-card business-term-notice"
          role="status"
        >
          {{ workingDraftNotice }}
        </p>

        <section
          v-if="properties.length"
          class="business-term-content-card business-concept-properties"
          aria-labelledby="business-term-properties-title"
        >
          <h2 id="business-term-properties-title">Properties</h2>
          <dl class="business-term-additional-grid">
            <div v-for="(property, index) in properties" :key="index">
              <dt>{{ property.name }}</dt>
              <dd>{{ property.value }}</dd>
            </div>
          </dl>
        </section>
      </div>

      <details
        v-if="!anonymousVisitor"
        class="business-term-content-card business-term-history-card business-term-disclosure"
        aria-labelledby="business-term-history-title"
      >
        <summary>
          <h2 id="business-term-history-title">Revision history</h2>
          <ChevronDown aria-hidden="true" />
        </summary>
        <p v-if="isReference" class="business-term-notice">
          Local relationship and mapping review history only. Local definitions are not
          independently versioned.
          <a :href="`#business-terms/${term.referenced_business_concept_id}`">View original item</a>
          for authoritative revisions.
        </p>
        <p v-if="revisionsError" class="business-term-context-error" role="status">
          {{ revisionsError }}
        </p>
        <BusinessTermRevisionHistory :term-id="term.id" :revisions="revisions" />
        <p v-if="!revisionsError && !revisions.length" class="business-term-notice">
          {{ isReference ? 'No local review revisions yet.' : 'No revision history available.' }}
        </p>
      </details>

      <details
        v-if="isStandardTerm"
        class="business-term-content-card business-term-relationships-card business-term-disclosure"
        aria-labelledby="business-term-relationships-title"
      >
        <summary>
          <h2 id="business-term-relationships-title">Relationships</h2>
          <ChevronDown aria-hidden="true" />
        </summary>
        <TermRelationshipsSection
          :term="term"
          :can-edit="canManageRelationships"
          @changed="term = $event"
          @loaded="(termId, rows) => (overviewRelationships = { termId, rows })"
        />
      </details>
      <TermRelationshipsSection
        v-else-if="!isBusinessConcept"
        :term="term"
        :can-edit="canManageRelationships"
        @changed="term = $event"
      />
      <CommentsSection v-if="!isBusinessConcept" entity-type="business_term" :entity-id="term.id" />
    </div>

    <!-- Both relationship directions and the conversation use the entire Collection workspace. -->
    <template v-if="isBusinessConcept && !explorer && !loading && term" #after-details>
      <div class="business-term-content business-term-content--concept">
        <TermRelationshipsSection
          :term="term"
          :can-edit="canManageRelationships"
          dense
          @changed="term = $event"
        />
        <CommentsSection entity-type="business_term" :entity-id="term.id" />
      </div>
    </template>

    <template v-if="!explorer" #sidebar>
      <template v-if="term">
        <BusinessReferenceInformationCard v-if="isReference" :term="term" />
        <BusinessTermInformationCard :term="term" :publication="isStandardTerm" />
        <TagsCard :entity-id="term.id" entity-type="business_term" :entity-name="term.name" />
        <template v-if="isStandardTerm">
          <MarketplaceInformationCard class="business-term-usage" title="Usage">
            <dl v-if="term.overview">
              <div v-for="row in usageRows" :key="row.label">
                <dt><component :is="row.icon" aria-hidden="true" />{{ row.label }}</dt>
                <dd>{{ row.count }}</dd>
              </div>
            </dl>
            <p v-else role="status">Usage information is unavailable. Reload the page to retry.</p>
          </MarketplaceInformationCard>
          <MarketplaceInformationCard class="business-term-related-content" title="Related content">
            <a :href="`#glossary/${term.glossary_id}`"
              >View in glossary <ArrowRight aria-hidden="true"
            /></a>
            <a :href="`#business-terms/${term.id}/relationships`"
              >Explore relationships <ArrowRight aria-hidden="true"
            /></a>
          </MarketplaceInformationCard>
        </template>
        <section
          v-else
          class="business-term-sidebar-card business-term-glossary-information"
          aria-labelledby="business-term-glossary-information-title"
        >
          <h2 id="business-term-glossary-information-title">
            {{
              term.kind && term.kind !== 'business_term'
                ? 'Collection information'
                : 'Glossary information'
            }}
          </h2>
          <p v-if="glossaryError" class="business-term-context-error" role="status">
            {{ glossaryError }}
          </p>
          <dl v-if="glossary">
            <div v-if="domain">
              <dt>Domain</dt>
              <dd class="business-term-domain">
                <DomainIconBadge :icon="domain.icon" size="small" />
                <a :href="`#domains/${domain.id}`">{{ domain.name }}</a>
              </dd>
            </div>
            <div v-else-if="domainError">
              <dt>Domain</dt>
              <dd class="business-term-context-error">
                {{ domainError }}
              </dd>
            </div>
            <div v-if="glossaryOwner">
              <dt>Owner</dt>
              <dd class="business-term-person">
                <UserLink
                  :user-id="glossaryOwner.id"
                  :display-name="ownerName(glossaryOwner)"
                  show-avatar
                />
              </dd>
            </div>
            <div v-else-if="usersError">
              <dt>Owner</dt>
              <dd class="business-term-context-error">
                {{ usersError }}
              </dd>
            </div>
            <div v-if="glossary.status">
              <dt>Visibility</dt>
              <dd>{{ glossary.status === 'public' ? 'Public' : 'Private' }}</dd>
            </div>
          </dl>
        </section>
      </template>
      <MarketplaceConfirmationDialog
        :open="removeOpen"
        title="Remove from this collection?"
        message="Only this virtual reference will be removed. The original item is kept. References used by relationships, mappings or retained review history cannot be removed."
        confirm-label="Remove reference"
        danger
        @decide="decideRemoval"
      />
    </template>
  </BusinessTermHero>
  <ReportIssueDialog
    v-if="reportOpen && term"
    :key="term.id"
    :subject="{ subject_type: 'business_term', subject_id: term.id, role: 'PRIMARY' }"
    :subject-name="term.name"
    :domain-id="glossary?.domain_id"
    :domain-name="domain?.name"
    @close="reportOpen = false"
    @reported="issueReported"
  />
  <IssueReportConfirmation
    v-if="issueConfirmation"
    :reference="issueConfirmation.reference"
    :domain-name="issueConfirmation.data_domain.name"
    @dismiss="issueConfirmation = null"
  />
</template>

<style scoped>
/* Separators within the overview keep its facts grouped without nesting framed cards. */
.business-term-overview-card {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-overview-card .business-term-definition {
  padding: 0;
  border: 0;
}
.business-term-overview-card .business-term-definition :deep(> h2) {
  margin-bottom: var(--space-2);
}
.business-term-overview-card .business-term-overview-details,
.business-term-overview-card .business-term-overview-draft {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.business-term-content--overview {
  --layout-card-gap: var(--space-3);

  gap: var(--layout-card-gap);
}
.business-term-content--overview .business-term-disclosure {
  padding-block: var(--space-3);
}

/* Concept overview panels share a frame while retaining the individual section headings. */
.business-concept-summary--ungrouped {
  display: contents;
}
.business-concept-summary {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-content--concept {
  gap: var(--space-3);
}
.business-concept-summary .business-term-content-card {
  padding: 0;
  border: 0;
  border-radius: 0;
}
.business-concept-summary
  :is(.business-concept-facts, .business-concept-properties, .business-term-notice) {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.business-concept-summary .business-term-content-card :deep(> h2) {
  margin-bottom: var(--space-2);
}
.business-concept-summary :is(.business-term-details-grid, .business-term-additional-grid) {
  gap: var(--space-2) var(--space-4);
}
.business-concept-summary .business-term-detail-item {
  display: grid;
  grid-template-columns: minmax(0, 0.8fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
}
.business-concept-summary .business-term-detail-item dt {
  margin: 0;
  overflow-wrap: anywhere;
}
.business-concept-summary .business-term-additional-grid dt {
  margin-bottom: var(--space-1);
  overflow-wrap: anywhere;
}
/* Give a trailing unpaired property room for its full wording. */
.business-concept-summary .business-term-additional-grid > :last-child:nth-child(odd) {
  grid-column: 1 / -1;
}

.business-term-criticality header,
.business-term-criticality li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
}

.business-term-criticality header {
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.business-term-criticality header h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}

.business-term-criticality a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--status-success);
  font-weight: var(--font-weight-semibold);
}

.business-term-criticality a svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.business-term-criticality ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.business-term-criticality li {
  padding-block: var(--space-2);
}

.business-term-criticality li + li {
  border-top: var(--border-width) solid var(--border-default);
}

.business-term-content {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
.business-term-content-card,
.business-term-sidebar-card {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-content-card h2,
.business-term-sidebar-card h2 {
  margin: 0 0 var(--space-4);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.business-term-definition-comparison {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
.business-term-definition--reference {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: var(--space-4);
}
.business-term-definition--reference :deep(> h2) {
  grid-column: 1;
  grid-row: 1;
}
.business-term-definition .business-reference-explanation {
  grid-column: 2;
  grid-row: 1;
  margin: 0 0 var(--space-4);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.business-term-definition--reference .business-term-definition-comparison {
  grid-column: 1 / -1;
}
.business-term-disclosure summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  list-style: none;
  cursor: pointer;
  color: var(--fg-primary);
}
.business-term-disclosure summary::-webkit-details-marker {
  display: none;
}
.business-term-disclosure summary svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.business-term-disclosure[open] summary svg {
  transform: rotate(180deg);
}
.business-term-usage :deep(> h2),
.business-term-related-content :deep(> h2) {
  margin-bottom: var(--space-2);
}
.business-term-usage dl {
  display: block;
}
.business-term-usage dl > div {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.business-term-usage dl > div:last-child {
  border: 0;
}
.business-term-usage dt {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin: 0;
  font-size: var(--font-size-caption);
  font-weight: normal;
}
.business-term-usage dd {
  margin: 0;
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}
.business-term-usage svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
  color: var(--status-success);
}
.business-term-related-content a {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-small);
  color: var(--status-success);
}
.business-term-related-content a + a {
  margin-top: var(--space-2);
}
.business-term-related-content svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.business-term-disclosure summary h2 {
  display: inline;
  margin: 0;
}
.business-term-disclosure[open] summary {
  margin-bottom: var(--space-4);
}
.business-reference-explanation {
  display: flex;
  align-items: start;
  gap: var(--space-2);
  margin: 0 0 var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.business-reference-explanation svg {
  flex-shrink: 0;
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  color: var(--status-info);
}
.business-local-definition-edit {
  margin-top: var(--space-4);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--status-info);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-local-definition-edit:hover {
  text-decoration: underline;
}

.business-term-details-grid,
.business-term-additional-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
  margin: 0;
}
.business-term-detail-item {
  min-width: 0;
}
.business-term-detail-item dt,
.business-term-additional-grid dt {
  margin-bottom: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.business-term-detail-item dd,
.business-term-additional-grid dd {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.business-term-detail-item a,
.business-term-glossary-information a {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.business-term-detail-item a:hover,
.business-term-glossary-information a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.business-term-person,
.business-term-domain {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.business-term-current-version :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--status-success);
}
.business-term-notice {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-glossary-information dl {
  display: grid;
  gap: var(--space-3);
  margin: 0;
}
.business-term-glossary-information dl > div {
  display: grid;
  grid-template-columns: minmax(4rem, 0.65fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
}
.business-term-glossary-information dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-glossary-information dd {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.business-term-domain :deep(.domain-icon-badge--small) {
  width: 28px;
  height: 28px;
}
.business-term-domain :deep(.domain-icon-badge--small .icon) {
  width: 16px;
  height: 16px;
}
.business-term-view-glossary {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-4);
  font-size: var(--font-size-small);
}
.business-term-view-glossary :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.business-term-context-error {
  color: var(--status-danger) !important;
  font-size: var(--font-size-caption) !important;
  font-weight: 400 !important;
}
.business-term-detail-state {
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
.business-term-detail-state--error [role='alert'] {
  color: var(--status-danger);
}
.secondary-button {
  min-height: 40px;
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
  cursor: pointer;
}
@media (max-width: 700px) {
  .business-term-definition--reference {
    display: block;
  }
  .business-term-content-card,
  .business-term-sidebar-card {
    padding: var(--space-4);
  }
  .business-term-details-grid,
  .business-term-additional-grid,
  .business-term-definition-comparison {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
