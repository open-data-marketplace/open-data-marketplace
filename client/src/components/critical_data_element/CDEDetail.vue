<script setup lang="ts">
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useContributionAccess } from '../../composables/useContributionAccess';
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import ClassificationCard from '../classification/ClassificationCard.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import { useClassifications } from '../../composables/useClassifications';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UserLink from '../shared/UserLink.vue';
import TagsCard from '../tags/TagsCard.vue';
import CommentsSection from '../comments/CommentsSection.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import { getUserIdentities, ApiError } from '../../services/auth';
import { getBusinessTerm } from '../../services/businessTerms';
import {
  getCDE,
  getCDEOptions,
  getCDEPermissions,
  getCDEAssets,
  transitionCDE,
  cdeLabel,
  cdeCriticalityTone,
  cdeStatusTone,
  type CDE,
  type CDEOptions,
  type CDEPermissions,
} from '../../services/criticalDataElements';
import type { CatalogueSummary } from '../../services/generated/catalogue_summary';
import CDEFormDialog from './CDEFormDialog.vue';
import { formatDate } from '../../utils/presentation';
import './cde.css';
const props = defineProps<{ id: number; currentUserIsAdmin?: boolean }>();
const row = ref<CDE | null>(null);
const options = ref<CDEOptions>({ enterprise: false, domains: [] });
const permissions = ref<CDEPermissions>({
  edit: false,
  approve: false,
  retire: false,
  reactivate: false,
});
const people = ref(new Map<number, string>());
const definition = ref('');
const assets = ref<CatalogueSummary[]>([]);
// Resolve the designation and its currently loaded related Assets together; confidentiality is independent of criticality.
const classificationBatch = useClassifications(() =>
  row.value?.id === props.id && !loading.value
    ? [
        { target_type: 'CRITICAL_DATA_ELEMENT' as const, target_id: row.value.id },
        ...assets.value.map((asset) => ({
          target_type: 'DATA_ASSET' as const,
          target_id: asset.id,
        })),
      ]
    : [],
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const assetsLoading = ref(false);
const assetsError = ref('');
const hasMoreAssets = ref(false);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const missing = ref(false);
const editing = ref(false);
const notice = ref('');
const action = ref<'approve' | 'retire' | 'reactivate' | null>(null);
const actionError = ref('');
let generation = 0;
function back() {
  /* Preserve optional filters on return, with a safe destination for deep links. */ if (
    window.history.state?.cdeOrigin
  )
    window.history.back();
  else window.location.hash = 'critical-data-elements';
}
function name(id: number | null) {
  /* Use safe identity summaries for governance attribution. */ return id
    ? (people.value.get(id) ?? `User #${id}`)
    : 'Not assigned';
}
function date(value: string | null) {
  /* API timestamps explicitly identify UTC. */ return value
    ? new Date(value).toLocaleString()
    : 'Not recorded';
}
async function load() {
  // Navigation races must not paint an earlier designation over the current detail.
  const current = ++generation;
  assetsLoading.value = false;
  loading.value = true;
  error.value = '';
  missing.value = false;
  permissions.value = { edit: false, approve: false, retire: false, reactivate: false };
  try {
    const [r, p, o] = await Promise.all([
      getCDE(props.id),
      getCDEPermissions(props.id),
      getCDEOptions(),
    ]);
    const [term, users] = await Promise.all([
      getBusinessTerm(r.business_term_id),
      getUserIdentities([r.owner_id, r.steward_id, r.approved_by, r.retired_by, r.created_by]),
    ]);
    if (current !== generation) return;
    row.value = r;
    permissions.value = p;
    options.value = o;
    definition.value = term.definition;
    people.value = new Map(
      users.map((u) => [u.id, `${u.firstname} ${u.lastname}`.trim() || u.username]),
    );
    assets.value = [];
    await moreAssets();
  } catch (caught) {
    if (current === generation) {
      error.value = caught instanceof Error ? caught.message : 'Unable to load CDE.';
      missing.value = caught instanceof ApiError && caught.status === 404;
    }
  } finally {
    if (current === generation) loading.value = false;
  }
}
async function moreAssets() {
  // Existing indirect associations load in bounded pages and never propagate criticality.
  if (assetsLoading.value) return;
  const current = generation;
  assetsLoading.value = true;
  assetsError.value = '';
  try {
    const found = await getCDEAssets(props.id, assets.value.length);
    if (current === generation) {
      assets.value.push(...found);
      hasMoreAssets.value = found.length === 10;
    }
  } catch (caught) {
    if (current === generation)
      assetsError.value =
        caught instanceof Error ? caught.message : 'Unable to load related assets.';
  } finally {
    if (current === generation) assetsLoading.value = false;
  }
}
async function confirm() {
  if (!(await contributions.check())) return;
  // The server checks both effective authority and the reviewed record version again.
  if (!row.value || !action.value || busy.value) return;
  const current = generation;
  busy.value = true;
  actionError.value = '';
  try {
    await transitionCDE(row.value, action.value);
    if (current !== generation) return;
    action.value = null;
    notice.value = 'Governance status updated.';
    busy.value = false;
    await load();
  } catch (caught) {
    if (current === generation)
      actionError.value = caught instanceof Error ? caught.message : 'Unable to update status.';
  } finally {
    if (current === generation) busy.value = false;
  }
}
async function saved() {
  /* Refresh authoritative metadata and actions after an edit. */ editing.value = false;
  notice.value = 'Critical Data Element saved.';
  await load();
}
watch(
  () => props.id,
  () => {
    editing.value = false;
    busy.value = false;
    action.value = null;
    actionError.value = '';
    row.value = null;
    notice.value = '';
    void load();
  },
);
onMounted(load);
onBeforeUnmount(() => {
  /* Ignore requests after leaving this detail. */ ++generation;
});
const contributions = useContributionAccess(
  'critical_data_element',
  () => ({ resourceId: props.id }),
  'contribute',
);
</script>
<template>
  <MarketplacePage
    as="section"
    class="cde-page"
    hero-family="critical-data-element"
    :hero-visible="!!(row && !loading && !error)"
    :breadcrumbs="[
      { label: 'Home', href: '#discover' },
      { label: 'Critical data elements', href: '#critical-data-elements' },
      { label: row?.business_term.name ?? 'Detail' },
    ]"
    ><template #header
      ><MarketplacePageHeader
        v-if="row"
        embedded
        hero-family="critical-data-element"
        entity-emphasis="detail"
        hero-size="standard"
        variant="banner"
        :show-brand-statement="false"
      >
        <template #identity
          ><div class="cde-heading cde-heading--identity">
            <EntityIcon
              class="entity-hero-icon"
              entity-type="critical_data_element"
              size="xl"
              variant="soft"
            />
            <div>
              <h1>{{ row.business_term.name }}</h1>
              <p>{{ row.data_domain?.name ?? 'Enterprise · All domains' }}</p>
              <div class="tag-pills">
                <MarketplaceStatusBadge
                  :label="row.is_enterprise ? 'Enterprise CDE' : 'Domain CDE'"
                  :tone="row.is_enterprise ? 'info' : 'success'"
                /><MarketplaceStatusBadge
                  :label="cdeLabel(row.criticality)"
                  :tone="cdeCriticalityTone(row.criticality)"
                /><MarketplaceStatusBadge
                  :label="cdeLabel(row.status)"
                  :tone="cdeStatusTone(row.status)"
                />
              </div>
            </div></div></template
        ><template #action
          ><div class="tag-actions">
            <button
              v-if="permissions.edit && contributions.allowed.value"
              class="tag-button"
              @click="editing = true"
            >
              Edit CDE</button
            ><template
              v-for="operation in ['approve', 'retire', 'reactivate'] as const"
              :key="operation"
              ><button
                v-if="permissions[operation] && contributions.allowed.value"
                class="tag-button"
                :class="{ 'tag-button--primary': operation === 'approve' }"
                @click="
                  action = operation;
                  actionError = '';
                "
              >
                {{ cdeLabel(operation) }}
              </button></template
            >
          </div>
        </template></MarketplacePageHeader
      ></template
    >

    <a class="cde-link" href="#critical-data-elements" @click.prevent="back">← Back to CDEs</a>
    <ContributionNotice :message="contributions.message.value" />
    <p v-if="loading" class="cde-state" role="status">Loading Critical Data Element…</p>
    <div v-else-if="error" class="tag-error" role="alert">
      <h1 v-if="missing">Critical Data Element not found</h1>
      {{ error }} <button v-if="!missing" class="cde-link" @click="load">Retry</button>
    </div>
    <template v-else-if="row">
      <p v-if="notice" class="tag-notice" role="status">{{ notice }}</p>
      <MarketplaceDetailLayout sidebar="expanded" class="cde-detail-layout">
        <div class="cde-stack">
          <article class="cde-card">
            <h2>Business term definition</h2>
            <p class="cde-prose">{{ definition || 'No definition provided.' }}</p>
            <a :href="`#business-terms/${row.business_term_id}`" class="cde-link"
              >View Business Term →</a
            >
          </article>
          <article class="cde-card">
            <h2>Business justification</h2>
            <p class="cde-prose">{{ row.justification }}</p>
          </article>
          <article class="cde-card">
            <h2>Business impact</h2>
            <p class="cde-prose">{{ row.business_impact || 'No business impact recorded.' }}</p>
          </article>
          <article class="cde-card">
            <h2>Governance and review</h2>
            <p>
              {{
                row.is_enterprise
                  ? 'Governed by Marketplace administrators.'
                  : 'Governed by the authorized Data Domain team.'
              }}
            </p>
            <p>
              Next review:
              <strong>{{ row.review_date ? formatDate(row.review_date) : 'Not scheduled' }}</strong>
            </p>
            <p v-if="row.status === 'RETIRED'">
              Reactivate this designation as proposed before editing. A new approval is required.
            </p>
          </article>
          <article class="cde-card">
            <h2>Related data assets</h2>
            <p>
              Data Assets associated through this Business Term’s published Data Products.
              Applicable confidentiality can propagate; criticality does not.
            </p>
            <p v-if="assetsError" class="tag-error" role="alert">
              {{ assetsError }} <button class="cde-link" @click="moreAssets">Retry</button>
            </p>
            <p v-else-if="!assets.length && !assetsLoading">No related Data Assets.</p>
            <ul class="cde-assets-list">
              <li v-for="asset in assets" :key="asset.id">
                <a :href="`#assets/${asset.id}`" class="cde-link">{{ asset.name }}</a>
                <ClassificationBadge
                  :result="classifications.get(`DATA_ASSET:${asset.id}`)"
                  linked
                  v-if="classifications.get(`DATA_ASSET:${asset.id}`)"
                  :code="
                    classifications.get(`DATA_ASSET:${asset.id}`)!.effective_classification.code
                  "
                />
              </li>
            </ul>
            <button
              v-if="hasMoreAssets"
              class="tag-button"
              :disabled="assetsLoading"
              @click="moreAssets"
            >
              {{ assetsLoading ? 'Loading…' : 'Load more assets' }}
            </button>
          </article>
          <!-- The designation owns its discussion independently of the linked Business Term. -->
          <CommentsSection :key="row.id" entity-type="critical_data_element" :entity-id="row.id" />
        </div>
        <aside class="cde-stack">
          <article class="cde-card">
            <h2>Ownership</h2>
            <dl>
              <dt>Business owner</dt>
              <dd>
                <UserLink
                  :user-id="row.owner_id"
                  :display-name="name(row.owner_id)"
                  :show-avatar="!!row.owner_id"
                />
              </dd>
              <dt>Data steward</dt>
              <dd>
                <UserLink
                  :user-id="row.steward_id"
                  :display-name="name(row.steward_id)"
                  :show-avatar="!!row.steward_id"
                />
              </dd>
            </dl>
          </article>
          <ClassificationCard
            :target="{ target_type: 'CRITICAL_DATA_ELEMENT', target_id: row.id }"
            :entity-name="row.business_term.name"
            :result="classifications.get(`CRITICAL_DATA_ELEMENT:${row.id}`)"
            :loading="classificationsLoading"
            :error="classificationsError"
            :can-manage="currentUserIsAdmin"
            @retry="classificationBatch.reload"
            @saved="classificationBatch.reload"
          />
          <!-- Global tags describe the designation independently of its Business Term. -->
          <TagsCard
            entity-type="critical_data_element"
            :entity-id="row.id"
            :entity-name="row.business_term.name"
            @saved="classificationBatch.reload"
          />
          <article class="cde-card">
            <h2>Designation scope</h2>
            <p>{{ row.is_enterprise ? 'Enterprise · All domains' : row.data_domain?.name }}</p>
            <p>
              {{
                row.is_enterprise
                  ? 'Enterprise designation coexists with domain-specific CDEs; it does not replace their governance decisions.'
                  : 'This designation applies within the specified Data Domain.'
              }}
            </p>
          </article>
          <article class="cde-card">
            <h2>Approval details</h2>
            <dl>
              <dt>Approved by</dt>
              <dd><UserLink :user-id="row.approved_by" :display-name="name(row.approved_by)" /></dd>
              <dt>Approved at</dt>
              <dd>{{ date(row.approved_at) }}</dd>
              <template v-if="row.retired_at"
                ><dt>Retired by</dt>
                <dd>{{ name(row.retired_by) }}</dd>
                <dt>Retired at</dt>
                <dd>{{ date(row.retired_at) }}</dd></template
              >
            </dl>
          </article>
          <article class="cde-card">
            <h2>Record information</h2>
            <dl>
              <dt>Created by</dt>
              <dd>{{ name(row.created_by) }}</dd>
              <dt>Created</dt>
              <dd>{{ date(row.created_at) }}</dd>
              <dt>Last updated</dt>
              <dd>{{ date(row.updated_at) }}</dd>
              <dt>Version</dt>
              <dd>{{ row.row_version }}</dd>
            </dl>
          </article>
        </aside>
      </MarketplaceDetailLayout>
      <CDEFormDialog
        v-if="editing"
        :row="row"
        :options="options"
        :people="people"
        @close="
          editing = false;
          load();
        "
        @saved="saved"
      />
      <MarketplaceDialog
        entity-type="critical_data_element"
        v-if="action"
        :title="`${cdeLabel(action)} CDE`"
        :busy="busy"
        @close="action = null"
        ><p>
          {{
            action === 'approve'
              ? 'Approve this governance designation for the reviewed Business Term?'
              : action === 'retire'
                ? 'Retire this designation? Its history and scope are preserved.'
                : 'Reactivate as proposed? Previous approval is cleared and a new approval will be required.'
          }}
        </p>
        <p v-if="actionError" class="tag-error" role="alert">{{ actionError }}</p>
        <template #footer
          ><button class="tag-button" :disabled="busy" @click="action = null">Cancel</button
          ><button class="tag-button tag-button--primary" :disabled="busy" @click="confirm">
            {{ busy ? 'Saving…' : `Confirm ${action}` }}
          </button></template
        ></MarketplaceDialog
      >
    </template>
  </MarketplacePage>
</template>
