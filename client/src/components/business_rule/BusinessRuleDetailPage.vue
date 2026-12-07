<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowLeft, ArrowUpRight, Pencil } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import { viewReturnRoute } from '../../composables/usePersistentViewState';
import {
  getBusinessRule,
  getBusinessRuleVersions,
  listRuleManagementDomains,
  type BusinessRuleDetail,
  type BusinessRuleVersionPage,
  type UserDomainReference,
} from '../../services/businessRules';
import { getQualityCheck, type DataQualityCheckRead } from '../../services/dataQuality';
import { listLogicalAttributes } from '../../services/logicalDataModels';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import AppSelect from '../shared/AppSelect.vue';
import AssetQualityCheckDialog from '../data_quality/AssetQualityCheckDialog.vue';
import './businessRuleDetail.css';

const props = defineProps<{ ruleId: number }>();
const rule = ref<BusinessRuleDetail | null>(null);
const domains = ref<UserDomainReference[]>([]);
const loading = ref(true);
const error = ref('');
const history = ref<BusinessRuleVersionPage | null>(null);
const historyOffset = ref(0);
const historyLoading = ref(false);
const historyError = ref('');
const expandedHistory = ref(false);
const activeSection = ref('overview');
const content = ref<HTMLElement | null>(null);
const check = ref<DataQualityCheckRead | null>(null);
const openingCheck = ref<number | null>(null);
const openingAttribute = ref<number | null>(null);
const checkError = ref('');
const attributeError = ref('');
let sequence = 0;
let historySequence = 0;
let checkSequence = 0;
let attributeSequence = 0;
let alive = true;
// Read authority and management authority remain independent; a failed permission read hides editing only.
void listRuleManagementDomains()
  .then((items) => {
    if (alive) domains.value = items;
  })
  .catch(() => {});
const canEdit = computed(
  () =>
    rule.value?.is_latest_version &&
    contributions.allowed.value &&
    domains.value.some((domain) => domain.id === rule.value?.data_domain.id),
);
const back = computed(() => viewReturnRoute('#business-rules'));
// Catalogue labels and dates use the reader's language and locale without changing the stored snapshot.
const label = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();
const date = (value: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value));
const dateTime = (value: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  );
// Counts describe only explicit mappings on the version being read.
const sections = computed(() => [
  { id: 'overview', label: 'Overview', count: null },
  { id: 'entities', label: 'Logical entities', count: rule.value?.logical_entities.length ?? 0 },
  {
    id: 'attributes',
    label: 'Logical attributes',
    count: rule.value?.logical_attributes.length ?? 0,
  },
  { id: 'checks', label: 'Quality checks', count: rule.value?.data_quality_checks.length ?? 0 },
  { id: 'history', label: 'Version history', count: null },
]);
const versionOptions = computed(() => {
  // Keep the selected historical version available even when browsing a different history page.
  const items = history.value?.items ?? [];
  const current = rule.value;
  const options = items.map((item) => ({
    value: item.id,
    label: `Version ${item.version}${item.id === current?.latest_version_id ? ' · Latest' : ''}`,
  }));
  if (current && !options.some((item) => item.value === current.id))
    options.unshift({
      value: current.id,
      label: `Version ${current.version}${current.is_latest_version ? ' · Latest' : ''}`,
    });
  return options;
});
async function loadHistory() {
  // History failure does not hide the selected snapshot or its explicit relationships.
  const current = ++historySequence;
  const identity = props.ruleId;
  historyLoading.value = true;
  historyError.value = '';
  try {
    const result = await getBusinessRuleVersions(identity, historyOffset.value);
    if (current === historySequence && identity === props.ruleId && alive) history.value = result;
  } catch {
    if (current === historySequence && alive)
      historyError.value = 'Version history could not be loaded.';
  } finally {
    if (current === historySequence && alive) historyLoading.value = false;
  }
}
async function load() {
  // Route changes invalidate all pending evidence so older responses cannot populate another Rule.
  const current = ++sequence;
  historySequence++;
  checkSequence++;
  attributeSequence++;
  loading.value = true;
  error.value = '';
  rule.value = null;
  history.value = null;
  historyOffset.value = 0;
  expandedHistory.value = false;
  activeSection.value = 'overview';
  check.value = null;
  openingCheck.value = null;
  openingAttribute.value = null;
  checkError.value = '';
  attributeError.value = '';
  try {
    const result = await getBusinessRule(props.ruleId);
    if (current !== sequence || !alive) return;
    rule.value = result;
    void loadHistory();
  } catch (caught) {
    if (current !== sequence || !alive) return;
    error.value =
      caught instanceof ApiError && caught.status === 404
        ? 'Business Rule not found.'
        : caught instanceof ApiError && caught.status === 403
          ? 'You do not have permission to view this Business Rule.'
          : 'Business Rule could not be loaded.';
  } finally {
    if (current === sequence && alive) loading.value = false;
  }
}
async function goToSection(id: string) {
  // Section buttons reveal the corresponding content without conflicting with the application's hash routes.
  activeSection.value = id;
  if (id === 'history') expandedHistory.value = true;
  await nextTick();
  content.value?.querySelector<HTMLElement>(`[data-rule-section="${id}"]`)?.scrollIntoView({
    block: 'start',
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
  });
}
function selectVersion(id: number) {
  // Bookmarks always identify the exact immutable snapshot the reader selected.
  window.location.hash = `business-rules/${id}`;
}
async function openCheck(id: number) {
  // Load the full Check contract only when requested, then reuse the existing evidence dialog.
  const current = ++checkSequence;
  openingCheck.value = id;
  checkError.value = '';
  try {
    const result = await getQualityCheck(id);
    if (current === checkSequence && alive) check.value = result;
  } catch {
    if (current === checkSequence && alive)
      checkError.value = 'This check could not be opened. Try View check again.';
  } finally {
    if (current === checkSequence && alive) openingCheck.value = null;
  }
}
async function openAttribute(id: number, entityId: number) {
  // Attribute mappings do not imply an Entity mapping; resolve the readable parent context independently.
  const current = ++attributeSequence;
  openingAttribute.value = id;
  attributeError.value = '';
  try {
    const result = await listLogicalAttributes(entityId, { limit: 1 });
    if (current === attributeSequence && alive)
      window.location.hash = `logical-data-models/${result.model.id}/explorer?entity=${entityId}&attribute=${id}`;
  } catch {
    if (current === attributeSequence && alive)
      attributeError.value =
        'This attribute is unavailable in the logical catalogue. Try its name again.';
  } finally {
    if (current === attributeSequence && alive) openingAttribute.value = null;
  }
}
watch(() => props.ruleId, load, { immediate: true });
onBeforeUnmount(() => {
  // Requests from a closed detail page must never navigate or open a dialog later.
  alive = false;
  sequence++;
  historySequence++;
  checkSequence++;
  attributeSequence++;
});
const contributions = useContributionAccess(
  'business_rule',
  () => ({ resourceId: props.ruleId }),
  'contribute',
  () => !!rule.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  sections.value.map((item) => ({ ...item, controlId: `business-rule-section-${item.id}` })),
);
</script>
<template>
  <MarketplacePage
    class="rule-detail"
    hero-family="business-rule"
    background="gradient"
    title-id="rule-detail-title"
    :title="rule?.name ?? 'Business Rule'"
    :eyebrow="rule ? `Business Rule · ${rule.code}` : 'Business Rule'"
    :breadcrumbs="[
      { label: 'Business Rules', href: back },
      { label: rule?.name ?? 'Business Rule' },
    ]"
  >
    <template #leading
      ><EntityIcon entity-type="business_rule" size="xl" variant="soft" class="entity-hero-icon"
    /></template>
    <template v-if="rule" #status>
      <div class="rule-detail__badges">
        <MarketplaceStatusBadge
          :label="label(rule.status)"
          :tone="rule.status === 'published' ? 'success' : 'neutral'"
        />
        <MarketplaceStatusBadge :label="label(rule.rule_type)" />
        <MarketplaceStatusBadge
          :label="`${label(rule.severity)} severity`"
          :tone="rule.severity === 'critical' ? 'danger' : 'neutral'"
        />
        <MarketplaceStatusBadge
          :label="`v${rule.version} · ${rule.is_latest_version ? 'Latest version' : 'Historical version'}`"
        />
      </div>
    </template>
    <template v-if="rule" #actions>
      <div class="rule-detail__actions">
        <a
          v-if="canEdit"
          :href="`#business-rules/${rule.id}/edit`"
          class="button button-primary button-secondary"
          ><Pencil :size="16" aria-hidden="true" />Edit rule</a
        >
        <span>Updated {{ date(rule.updated_at) }}</span>
      </div>
    </template>
    <template v-if="rule" #navigation>
      <MarketplacePageNavigation
        scope="page"
        class="rule-detail__navigation"
        aria-label="Business Rule sections"
        :items="pageNavigationItems"
        :active-id="activeSection"
        mode="sections"
        @select="goToSection"
        current="location"
      />
    </template>
    <div ref="content">
      <ContributionNotice :message="contributions.message.value" />
      <MarketplaceLoadingRows v-if="loading" label="Loading Business Rule…" :rows="4" />
      <div v-else-if="error" role="alert" class="rule-detail__card">
        <h2>{{ error }}</h2>
        <button type="button" class="button button-secondary" @click="load">
          Retry Business Rule</button
        ><a :href="back">Back to Business Rules</a>
      </div>
      <template v-else-if="rule">
        <!-- Historical content is readable, but only the latest snapshot can be extended by an editor. -->
        <div v-if="!rule.is_latest_version" class="rule-detail__historical" role="status">
          You are viewing version {{ rule.version }}. The latest version is v{{
            rule.latest_version
          }}. <a :href="`#business-rules/${rule.latest_version_id}`">Open latest version</a>
        </div>
        <MarketplaceDetailLayout class="rule-detail__layout" position="right">
          <div class="rule-detail__main">
            <section
              class="rule-detail__card"
              data-rule-section="overview"
              aria-labelledby="rule-requirement-heading"
            >
              <h2 id="rule-requirement-heading">Business requirement</h2>
              <p class="rule-detail__description">
                {{ rule.description || 'No description recorded.' }}
              </p>
              <div class="rule-detail__expression-heading">
                <h3>Rule expression</h3>
                <span v-if="rule.expression_language" class="rule-detail__language">{{
                  rule.expression_language
                }}</span>
              </div>
              <pre v-if="rule.expression" class="rule-detail__expression">{{
                rule.expression
              }}</pre>
              <p v-else class="rule-detail__empty">No expression recorded.</p>
            </section>
            <div class="rule-detail__relationships">
              <section
                class="rule-detail__card"
                data-rule-section="entities"
                aria-labelledby="rule-entities-heading"
              >
                <header class="rule-detail__section-heading">
                  <EntityIcon entity-type="logical_entity" size="md" />
                  <div>
                    <h2 id="rule-entities-heading">
                      Logical entities
                      <span class="rule-detail__count">{{ rule.logical_entities.length }}</span>
                    </h2>
                    <p>Entities this rule explicitly applies to.</p>
                  </div>
                </header>
                <p v-if="!rule.logical_entities.length" class="rule-detail__empty">
                  No logical entities linked.
                </p>
                <table v-else class="rule-detail__table">
                  <caption class="sr-only">
                    Linked logical entities
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Entity</th>
                      <th scope="col">Logical data model</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="entity in rule.logical_entities" :key="entity.id">
                      <td>
                        <a
                          :href="`#logical-data-models/${entity.logical_data_model_id}/explorer?entity=${entity.id}`"
                          >{{ entity.name }}</a
                        ><small>{{ entity.code }}</small>
                      </td>
                      <td>
                        <a
                          :href="`#logical-data-models/${entity.logical_data_model_id}/entities`"
                          >{{ entity.logical_data_model_name }}</a
                        >
                      </td>
                    </tr>
                  </tbody>
                </table>
              </section>
              <section
                class="rule-detail__card"
                data-rule-section="attributes"
                aria-labelledby="rule-attributes-heading"
              >
                <header class="rule-detail__section-heading">
                  <EntityIcon entity-type="logical_attribute" size="md" />
                  <div>
                    <h2 id="rule-attributes-heading">
                      Logical attributes
                      <span class="rule-detail__count">{{ rule.logical_attributes.length }}</span>
                    </h2>
                    <p>Attributes this rule explicitly applies to.</p>
                  </div>
                </header>
                <p v-if="!rule.logical_attributes.length" class="rule-detail__empty">
                  No logical attributes linked.
                </p>
                <table v-else class="rule-detail__table">
                  <caption class="sr-only">
                    Linked logical attributes
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Attribute</th>
                      <th scope="col">Entity / Model</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="attribute in rule.logical_attributes" :key="attribute.id">
                      <td>
                        <button
                          class="rule-detail__text-link"
                          type="button"
                          :disabled="openingAttribute !== null"
                          @click="openAttribute(attribute.id, attribute.logical_entity_id)"
                        >
                          {{
                            openingAttribute === attribute.id ? 'Opening…' : attribute.name
                          }}</button
                        ><small>{{ attribute.code }}</small>
                      </td>
                      <td>
                        {{ attribute.logical_entity_name
                        }}<small>{{
                          attribute.logical_data_model_name || 'Model unavailable'
                        }}</small>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <p v-if="attributeError" role="alert">{{ attributeError }}</p>
              </section>
            </div>
            <section
              class="rule-detail__card"
              data-rule-section="checks"
              aria-labelledby="rule-checks-heading"
            >
              <header class="rule-detail__section-heading">
                <EntityIcon entity-type="data_quality" size="md" />
                <div>
                  <h2 id="rule-checks-heading">
                    Data Quality Checks
                    <span class="rule-detail__count">{{ rule.data_quality_checks.length }}</span>
                  </h2>
                  <p>Checks that implement or provide evidence for this requirement.</p>
                </div>
              </header>
              <p v-if="!rule.data_quality_checks.length" class="rule-detail__empty">
                No Data Quality Checks linked.
              </p>
              <div
                v-else
                class="rule-detail__check-scroll"
                role="region"
                aria-label="Linked Data Quality Checks"
                tabindex="0"
              >
                <table class="rule-detail__table rule-detail__checks">
                  <thead>
                    <tr>
                      <th scope="col">Check</th>
                      <th scope="col">Data Asset / Source System</th>
                      <th scope="col">Type</th>
                      <th scope="col">Severity</th>
                      <th scope="col">Lifecycle</th>
                      <th scope="col"><span class="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="item in rule.data_quality_checks" :key="item.id">
                      <td>
                        <button
                          type="button"
                          class="rule-detail__text-link"
                          :disabled="openingCheck !== null"
                          @click="openCheck(item.id)"
                        >
                          {{ item.name }}
                        </button>
                      </td>
                      <td>
                        <a :href="`#assets/${item.asset_id}?tab=data-quality`">{{
                          item.asset_name || `Asset ${item.asset_id}`
                        }}</a
                        ><small>{{ item.source_system_name || 'Source system unavailable' }}</small>
                      </td>
                      <td>{{ item.check_type ? label(item.check_type) : '—' }}</td>
                      <td>{{ label(item.severity) }}</td>
                      <td>
                        <MarketplaceStatusBadge
                          :label="label(item.status)"
                          :tone="item.status === 'active' ? 'success' : 'neutral'"
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          class="rule-detail__text-link rule-detail__view-check"
                          :aria-label="`View check ${item.name}`"
                          :disabled="openingCheck !== null"
                          @click="openCheck(item.id)"
                        >
                          {{ openingCheck === item.id ? 'Opening…' : 'View check'
                          }}<ArrowUpRight :size="14" aria-hidden="true" />
                        </button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p v-if="checkError" role="alert">{{ checkError }}</p>
            </section>
            <section
              v-if="expandedHistory"
              class="rule-detail__card"
              data-rule-section="history"
              aria-labelledby="rule-history-heading"
            >
              <h2 id="rule-history-heading">Version history</h2>
              <MarketplaceLoadingRows
                v-if="historyLoading"
                label="Loading version history…"
                :rows="2"
              />
              <div v-else-if="historyError" role="alert">
                {{ historyError }}
                <button type="button" class="rule-detail__text-link" @click="loadHistory">
                  Retry version history
                </button>
              </div>
              <ul v-else-if="history" class="rule-detail__history-list">
                <li v-for="version in history.items" :key="version.id">
                  <a :href="`#business-rules/${version.id}`"
                    >Version {{ version.version
                    }}{{ version.id === rule.latest_version_id ? ' · Latest' : '' }}</a
                  ><MarketplaceStatusBadge
                    :label="label(version.status)"
                    :tone="version.status === 'published' ? 'success' : 'neutral'"
                  /><span
                    >{{ version.created_by.display_name }} ·
                    {{ dateTime(version.created_at) }}</span
                  >
                  <p>{{ version.change_reason || 'No change reason recorded.' }}</p>
                </li>
              </ul>
              <nav
                v-if="history && history.total > history.limit"
                class="rule-detail__pagination"
                aria-label="Business Rule history pages"
              >
                <button
                  type="button"
                  class="button button-secondary"
                  :disabled="historyLoading || historyOffset === 0"
                  @click="
                    historyOffset -= history.limit;
                    loadHistory();
                  "
                >
                  Newer</button
                ><span
                  >{{ historyOffset + 1 }}–{{
                    Math.min(historyOffset + history.limit, history.total)
                  }}
                  of {{ history.total }}</span
                ><button
                  type="button"
                  class="button button-secondary"
                  :disabled="historyLoading || historyOffset + history.limit >= history.total"
                  @click="
                    historyOffset += history.limit;
                    loadHistory();
                  "
                >
                  Older
                </button>
              </nav>
            </section>
            <a :href="back" class="rule-detail__back"
              ><ArrowLeft :size="16" aria-hidden="true" />Back to Business Rules</a
            >
          </div>
          <aside class="rule-detail__sidebar" aria-label="Business Rule governance and history">
            <section class="rule-detail__card">
              <h2>Governance</h2>
              <dl class="rule-detail__governance">
                <dt>Data Domain</dt>
                <dd>
                  <a :href="`#domains/${rule.data_domain.id}`">{{ rule.data_domain.name }}</a>
                </dd>
                <dt>Rule owner</dt>
                <dd>
                  <template v-if="rule.owner"
                    ><InitialsAvatar :name="rule.owner.display_name" size="small" /><a
                      :href="`#users/${rule.owner.id}`"
                      >{{ rule.owner.display_name }}</a
                    ></template
                  ><span v-else>Not assigned</span>
                </dd>
                <dt>Steward</dt>
                <dd>
                  <template v-if="rule.steward"
                    ><InitialsAvatar :name="rule.steward.display_name" size="small" /><a
                      :href="`#users/${rule.steward.id}`"
                      >{{ rule.steward.display_name }}</a
                    ></template
                  ><span v-else>Not assigned</span>
                </dd>
              </dl>
              <div class="rule-detail__rule-key">
                <h3>Rule key</h3>
                <code>{{ rule.rule_key }}</code>
              </div>
            </section>
            <section class="rule-detail__card">
              <h2>Version &amp; history</h2>
              <AppSelect
                id="business-rule-version"
                label="Rule version"
                label-hidden
                :model-value="rule.id"
                :options="versionOptions"
                :disabled="historyLoading || !!historyError"
                @update:model-value="selectVersion"
              />
              <p v-if="historyLoading" role="status">Loading version history…</p>
              <p v-if="historyError" role="alert">
                {{ historyError }}
                <button class="rule-detail__text-link" type="button" @click="loadHistory">
                  Retry version history
                </button>
              </p>
              <dl class="rule-detail__governance">
                <dt>Created by</dt>
                <dd>{{ rule.created_by.display_name }}</dd>
                <dt>Created</dt>
                <dd>{{ dateTime(rule.created_at) }}</dd>
              </dl>
              <h3>Change reason</h3>
              <p>{{ rule.change_reason || 'No change reason recorded.' }}</p>
              <div class="rule-detail__history-note">
                <p>Each version preserves its content and relationship mappings.</p>
                <button
                  class="rule-detail__text-link"
                  type="button"
                  @click="goToSection('history')"
                >
                  View
                  {{
                    history ? `${history.total === 1 ? 'the' : 'all'} ${history.total}` : 'recorded'
                  }}
                  {{ history?.total === 1 ? 'version' : 'versions' }}
                  <ArrowUpRight :size="14" aria-hidden="true" /></button
                ><a
                  v-if="rule.previous_version_id"
                  :href="`#business-rules/${rule.previous_version_id}`"
                  >Previous version</a
                >
              </div>
            </section>
          </aside>
        </MarketplaceDetailLayout>
      </template>
    </div>
    <template #dialogs
      ><AssetQualityCheckDialog v-if="check" :check="check" @close="check = null"
    /></template>
  </MarketplacePage>
</template>
