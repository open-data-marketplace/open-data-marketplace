<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue';
import { ApiError } from '../../services/auth';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import {
  createBusinessRule,
  createBusinessRuleVersion,
  getBusinessRule,
  listRuleManagementDomains,
  type BusinessRuleCreate,
  type BusinessRuleDetail,
  type BusinessRuleLookupItem,
  type RuleLinkKind,
  type UserDomainReference,
} from '../../services/businessRules';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import UserSelect from '../shared/UserSelect.vue';
import RuleLinkSection from './RuleLinkSection.vue';
import RuleLinkSelector from './RuleLinkSelector.vue';
const props = defineProps<{ ruleId?: number; initialDomainId?: number }>();
const loading = ref(true);
const saving = ref(false);
const loadError = ref('');
const saveError = ref('');
const errorSummary = ref<HTMLElement | null>(null);
const fieldErrors = ref<Record<string, string>>({});
const source = ref<BusinessRuleDetail | null>(null);
const domains = ref<UserDomainReference[]>([]);
const selector = ref<RuleLinkKind | null>(null);
const conflict = ref(false);
let alive = true;
// This is a complete pending snapshot; only the server controls version and predecessor identity.
const form = reactive<
  Omit<BusinessRuleCreate, 'rule_type'> & {
    rule_type: BusinessRuleCreate['rule_type'] | '';
    owner_id: number | null;
    steward_id: number | null;
  }
>({
  rule_key: '',
  name: '',
  code: '',
  rule_type: '',
  data_domain_id: 0,
  description: null,
  expression: null,
  expression_language: null,
  status: 'draft',
  severity: 'medium',
  owner_id: null,
  steward_id: null,
  change_reason: null,
});
const links = reactive<Record<RuleLinkKind, BusinessRuleLookupItem[]>>({
  entities: [],
  attributes: [],
  checks: [],
});
const editing = computed(() => props.ruleId !== undefined);
const title = computed(() => (editing.value ? 'Edit business rule' : 'Create business rule'));
const permitted = (id: number) => domains.value.some((domain) => domain.id === id);
const sourceAllowed = computed(() => !source.value || permitted(source.value.data_domain.id));
const canSave = computed(
  () =>
    !loading.value &&
    !saving.value &&
    !loadError.value &&
    sourceAllowed.value &&
    permitted(form.data_domain_id) &&
    (!source.value || source.value.is_latest_version),
);
const snapshot = () => ({
  ...form,
  ...Object.fromEntries(
    Object.entries(links).map(([kind, items]) => [
      kind,
      items.map((item) => item.id).sort((a, b) => a - b),
    ]),
  ),
});
const guard = useUnsavedChanges(snapshot, {
  ready: () => !loading.value,
  busy: () => saving.value,
});
let materialBaseline = '';
const materialSnapshot = () => JSON.stringify({ ...snapshot(), change_reason: undefined });
const materialChanged = computed(() => !editing.value || materialSnapshot() !== materialBaseline);
const ownerOptions = computed(() => [
  { value: null, label: 'None' },
  ...(source.value?.owner
    ? [{ value: source.value.owner.id, label: source.value.owner.display_name }]
    : []),
]);
const stewardOptions = computed(() => [
  { value: null, label: 'None' },
  ...(source.value?.steward
    ? [{ value: source.value.steward.id, label: source.value.steward.display_name }]
    : []),
]);
const ruleTypes: NonNullable<BusinessRuleCreate['rule_type']>[] = [
  'VALIDATION',
  'DERIVATION',
  'CALCULATION',
  'CLASSIFICATION',
  'RELATIONSHIP',
  'CONSTRAINT',
  'ELIGIBILITY',
  'RECONCILIATION',
  'TRANSFORMATION',
  'OTHER',
];
const label = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();
async function initialize() {
  // Direct links and refresh always re-read both the immutable source and current responsibilities.
  loading.value = true;
  loadError.value = '';
  try {
    const [allowed, row] = await Promise.all([
      listRuleManagementDomains(),
      props.ruleId ? getBusinessRule(props.ruleId) : Promise.resolve(null),
    ]);
    if (!alive) return;
    domains.value = allowed;
    source.value = row;
    if (row) {
      Object.assign(form, {
        rule_key: row.rule_key,
        name: row.name,
        code: row.code,
        rule_type: row.rule_type,
        data_domain_id: row.data_domain.id,
        description: row.description,
        expression: row.expression,
        expression_language: row.expression_language,
        status: row.status,
        severity: row.severity,
        owner_id: row.owner?.id ?? null,
        steward_id: row.steward?.id ?? null,
        change_reason: null,
      });
      links.entities = row.logical_entities.map((item) => ({
        id: item.id,
        name: item.name,
        context: item.logical_data_model_name,
      }));
      links.attributes = row.logical_attributes.map((item) => ({
        id: item.id,
        name: `${item.logical_entity_name}.${item.name}`,
        context: item.logical_data_model_name ?? `Entity ${item.logical_entity_id}`,
      }));
      links.checks = row.data_quality_checks.map((item) => ({
        id: item.id,
        name: item.name,
        context: `${item.asset_name ?? `Asset ${item.asset_id}`} · ${item.source_system_name ?? 'No Source System'}`,
      }));
    } else {
      // An unauthorized overview choice stays unselected; it is never replaced with a different domain.
      form.data_domain_id = props.initialDomainId
        ? permitted(props.initialDomainId)
          ? props.initialDomainId
          : 0
        : allowed.length === 1
          ? allowed[0].id
          : 0;
    }
    materialBaseline = materialSnapshot();
  } catch (caught) {
    if (alive)
      loadError.value =
        caught instanceof Error ? caught.message : 'The Business Rule editor could not be loaded.';
  } finally {
    if (alive) {
      loading.value = false;
      guard.markSaved();
    }
  }
}
function remove(kind: RuleLinkKind, id: number) {
  // Explicit removal affects this version draft only, including intentionally empty collections.
  links[kind] = links[kind].filter((item) => item.id !== id);
}
function apply(items: BusinessRuleLookupItem[]) {
  // Applying one dialog leaves every other association set intact.
  if (selector.value) links[selector.value] = items;
  selector.value = null;
}
function cancel() {
  // Return to the remembered catalogue filters only after the user resolves unsaved work.
  void guard.run(() => {
    window.location.hash = 'business-rules';
  });
}
async function openLatest() {
  // Resolve the successor first so a failed read cannot discard the entered draft.
  if (!source.value) return;
  try {
    const latest = await getBusinessRule(source.value.id);
    if (!alive) return;
    await guard.run(() => {
      window.location.hash = `business-rules/${latest.latest_version_id}/edit`;
    });
  } catch {
    saveError.value = 'The latest version could not be loaded. Your draft is kept.';
  }
}
async function save() {
  if (!(await contributions.check())) return;
  // Server validation remains authoritative even after a successful lookup or an open form.
  if (!canSave.value || !materialChanged.value || !form.rule_type) return;
  saving.value = true;
  saveError.value = '';
  fieldErrors.value = {};
  conflict.value = false;
  try {
    const payload = {
      ...form,
      rule_type: form.rule_type,
      description: form.description?.trim() || null,
      expression: form.expression?.trim() || null,
      expression_language: form.expression_language?.trim() || null,
      change_reason: form.change_reason?.trim() || null,
      logical_entity_ids: links.entities.map((item) => item.id),
      logical_attribute_ids: links.attributes.map((item) => item.id),
      data_quality_check_ids: links.checks.map((item) => item.id),
    };
    const { rule_key: ruleKey, ...version } = payload;
    const saved = props.ruleId
      ? await createBusinessRuleVersion(props.ruleId, version)
      : await createBusinessRule({ ...version, rule_key: ruleKey });
    if (!alive) return;
    guard.markSaved();
    window.location.hash = `business-rules?saved=${saved.id}&version=${saved.version}`;
  } catch (caught) {
    if (!alive) return;
    saveError.value =
      caught instanceof Error
        ? caught.message
        : 'The rule could not be saved. Your changes are kept.';
    conflict.value = caught instanceof ApiError && caught.status === 409 && editing.value;
    if (caught instanceof ApiError && Array.isArray(caught.detail)) {
      // Attach structured API validation to its field while retaining a readable error summary.
      for (const issue of caught.detail as { loc?: (string | number)[]; msg?: string }[]) {
        const key = issue.loc?.[1];
        if (typeof key === 'string') fieldErrors.value[key] = issue.msg ?? 'Invalid value';
      }
    }
    if (caught instanceof ApiError && caught.status === 403) {
      domains.value = await listRuleManagementDomains().catch(() => []);
      saveError.value += ' Your domain permissions may have changed. Your entered values are kept.';
    }
    await nextTick();
    errorSummary.value?.focus();
  } finally {
    if (alive) saving.value = false;
  }
}
void initialize();
onBeforeUnmount(() => {
  alive = false;
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('business_rule', () => ({
  resourceId: props.ruleId,
  domainId: form.data_domain_id || undefined,
}));
</script>
<template>
  <MarketplacePage
    hero-family="business-rule"
    :background="editing ? 'gradient' : 'image'"
    hero-class="rule-editor-banner"
    title-id="rule-editor-title"
    :breadcrumbs="[
      { label: 'Business Rules', href: '#business-rules' },
      { label: editing ? 'Edit rule' : 'Create rule' },
    ]"
    ><template #header
      ><MarketplacePageHeader
        hero-family="business-rule"
        embedded
        variant="banner"
        :title="title"
        title-id="rule-editor-title"
        :description="
          editing
            ? 'Update the definition, applicability and implementation links.'
            : 'Define a governed rule and link its applicability and implementation.'
        "
        brand-message="Clear rules. Trusted decisions."
        :show-brand-statement="!editing"
      >
        <template #leading>
          <EntityIcon
            entity-type="business_rule"
            size="xl"
            variant="soft"
            class="entity-hero-icon"
          />
        </template>
        <template v-if="source" #status
          ><strong class="rule-editor__badge"
            >{{ label(source.status) }} · v{{ source.version }}</strong
          ></template
        ></MarketplacePageHeader
      ></template
    >
    <div class="rule-editor">
      <p v-if="loading" role="status">Loading Business Rule editor…</p>
      <div v-else-if="loadError" role="alert">
        <p>{{ loadError }}</p>
        <button class="button button-secondary" @click="initialize">Retry</button>
      </div>
      <template v-else>
        <div v-if="!domains.length || !sourceAllowed" class="rule-editor__error" role="alert">
          {{
            source
              ? 'You do not have management permission for this rule’s current Data Domain. Editing is unavailable.'
              : 'No eligible Data Domain allows Business Rule contributions. Ask an administrator to review your responsibilities and Data quality & remediation settings.'
          }}
        </div>
        <div v-if="source && !source.is_latest_version" class="rule-editor__notice" role="status">
          A newer version exists. Historical versions are read-only.
          <button class="button button-secondary" @click="openLatest">Open latest version</button>
        </div>
        <p v-else-if="domains.length && sourceAllowed" class="rule-editor__notice">
          {{
            source
              ? `Saving creates version ${source.version + 1}. Version ${source.version} and its links remain unchanged.`
              : 'Creating this rule saves version 1.'
          }}
        </p>
        <ContributionNotice
          v-if="domains.length && sourceAllowed"
          :message="contributions.message.value"
        />
        <form v-if="domains.length && sourceAllowed" @submit.prevent="save">
          <div
            v-if="saveError"
            ref="errorSummary"
            class="rule-editor__error"
            role="alert"
            tabindex="-1"
          >
            <p>{{ saveError }}</p>
            <ul v-if="Object.keys(fieldErrors).length">
              <li v-for="(message, field) in fieldErrors" :key="field">
                {{ field }}: {{ message }}
              </li>
            </ul>
            <button
              v-if="conflict"
              class="button button-secondary"
              type="button"
              @click="openLatest"
            >
              Open latest version
            </button>
          </div>
          <fieldset
            :disabled="
              saving || !sourceAllowed || !domains.length || !!(source && !source.is_latest_version)
            "
            class="rule-editor__fields"
          >
            <div class="rule-editor__main">
              <section class="rule-editor__card">
                <h2>Rule definition</h2>
                <label
                  >Name *<input
                    v-model="form.name"
                    name="name"
                    required
                    maxlength="255"
                    :aria-invalid="!!fieldErrors.name"
                  /><small v-if="fieldErrors.name">{{ fieldErrors.name }}</small></label
                >
                <div class="rule-editor__pair">
                  <label
                    >Code *<input
                      v-model="form.code"
                      name="code"
                      required
                      maxlength="100"
                      :aria-invalid="!!fieldErrors.code"
                      :aria-describedby="fieldErrors.code ? 'rule-error-code' : undefined"
                    /><small v-if="fieldErrors.code" id="rule-error-code">{{
                      fieldErrors.code
                    }}</small></label
                  ><label
                    >Rule type *<select
                      v-model="form.rule_type"
                      name="rule_type"
                      required
                      :aria-invalid="!!fieldErrors.rule_type"
                      :aria-describedby="fieldErrors.rule_type ? 'rule-error-rule_type' : undefined"
                    >
                      <option disabled value="">Select a rule type</option>
                      <option v-for="type in ruleTypes" :key="type" :value="type">
                        {{ label(type) }}
                      </option></select
                    ><small v-if="fieldErrors.rule_type" id="rule-error-rule_type">{{
                      fieldErrors.rule_type
                    }}</small></label
                  >
                </div>
                <label
                  >Description<textarea
                    v-model="form.description"
                    name="description"
                    maxlength="10000"
                    rows="2"
                    :aria-invalid="!!fieldErrors.description"
                    :aria-describedby="
                      fieldErrors.description ? 'rule-error-description' : undefined
                    "
                  /><small v-if="fieldErrors.description" id="rule-error-description">{{
                    fieldErrors.description
                  }}</small>
                </label>
                <label class="rule-editor__language"
                  >Expression language<input
                    v-model="form.expression_language"
                    name="expression_language"
                    maxlength="100"
                    :aria-invalid="!!fieldErrors.expression_language"
                    :aria-describedby="
                      fieldErrors.expression_language ? 'rule-error-expression_language' : undefined
                    "
                  /><small
                    v-if="fieldErrors.expression_language"
                    id="rule-error-expression_language"
                    >{{ fieldErrors.expression_language }}</small
                  ></label
                >
                <label
                  >Expression (optional)<textarea
                    v-model="form.expression"
                    name="expression"
                    maxlength="10000"
                    rows="2"
                    class="rule-editor__expression"
                    :aria-invalid="!!fieldErrors.expression"
                    :aria-describedby="fieldErrors.expression ? 'rule-error-expression' : undefined"
                  /><small v-if="fieldErrors.expression" id="rule-error-expression">{{
                    fieldErrors.expression
                  }}</small>
                </label>
                <p class="rule-editor__hint">
                  Documents the rule logic. This expression is not executed here.
                </p>
              </section>
              <section class="rule-editor__card">
                <h2>Applies to</h2>
                <p>Link logical concepts explicitly. Links can span multiple logical models.</p>
                <RuleLinkSection
                  :read-only="!contributions.allowed.value"
                  kind="entities"
                  title="Logical Entities"
                  action="Add entities"
                  :items="links.entities"
                  @add="selector = 'entities'"
                  @remove="remove('entities', $event)"
                />
                <RuleLinkSection
                  :read-only="!contributions.allowed.value"
                  kind="attributes"
                  title="Logical Attributes"
                  action="Add attributes"
                  :items="links.attributes"
                  @add="selector = 'attributes'"
                  @remove="remove('attributes', $event)"
                />
                <p class="rule-editor__hint">
                  Attribute links do not automatically add entity links.
                </p>
              </section>
              <section class="rule-editor__card">
                <h2>Data Quality Checks</h2>
                <p>Checks provide implementation or evidence for this rule.</p>
                <RuleLinkSection
                  :read-only="!contributions.allowed.value"
                  kind="checks"
                  title="Linked checks"
                  action="Link checks"
                  :items="links.checks"
                  @add="selector = 'checks'"
                  @remove="remove('checks', $event)"
                />
              </section>
            </div>
            <aside class="rule-editor__side">
              <section class="rule-editor__card">
                <h2>Governance</h2>
                <label
                  >Data Domain *<select
                    v-model="form.data_domain_id"
                    name="data_domain_id"
                    required
                    :aria-invalid="!permitted(form.data_domain_id)"
                    :aria-describedby="
                      fieldErrors.data_domain_id ? 'rule-error-data_domain_id' : undefined
                    "
                  >
                    <option disabled :value="0">Select a Data Domain</option>
                    <option
                      v-if="form.data_domain_id && !permitted(form.data_domain_id)"
                      :value="form.data_domain_id"
                      disabled
                    >
                      {{ source?.data_domain.name ?? 'Unavailable domain' }} (not permitted)
                    </option>
                    <option v-for="domain in domains" :key="domain.id" :value="domain.id">
                      {{ domain.name }}
                    </option></select
                  ><small v-if="fieldErrors.data_domain_id" id="rule-error-data_domain_id">{{
                    fieldErrors.data_domain_id
                  }}</small></label
                >
                <p
                  v-if="form.data_domain_id && !permitted(form.data_domain_id)"
                  class="rule-editor__error"
                >
                  This Data Domain is no longer permitted. Choose an authorized domain explicitly.
                </p>
                <UserSelect
                  id="rule-owner"
                  v-model="form.owner_id"
                  label="Owner"
                  size="compact"
                  :options="ownerOptions"
                  :error="fieldErrors.owner_id"
                />
                <UserSelect
                  id="rule-steward"
                  v-model="form.steward_id"
                  label="Steward"
                  size="compact"
                  :options="stewardOptions"
                  :error="fieldErrors.steward_id"
                />
                <label
                  >Status<select
                    v-model="form.status"
                    name="status"
                    :aria-invalid="!!fieldErrors.status"
                    :aria-describedby="fieldErrors.status ? 'rule-error-status' : undefined"
                  >
                    <option
                      v-for="status in ['draft', 'published', 'retired']"
                      :key="status"
                      :value="status"
                    >
                      {{ label(status) }}
                    </option></select
                  ><small v-if="fieldErrors.status" id="rule-error-status">{{
                    fieldErrors.status
                  }}</small></label
                >
                <label
                  >Severity<select
                    v-model="form.severity"
                    name="severity"
                    :aria-invalid="!!fieldErrors.severity"
                    :aria-describedby="fieldErrors.severity ? 'rule-error-severity' : undefined"
                  >
                    <option
                      v-for="severity in ['low', 'medium', 'high', 'critical']"
                      :key="severity"
                      :value="severity"
                    >
                      {{ label(severity) }}
                    </option></select
                  ><small v-if="fieldErrors.severity" id="rule-error-severity">{{
                    fieldErrors.severity
                  }}</small></label
                >
              </section>
              <section class="rule-editor__card">
                <h2>Version details</h2>
                <label
                  >Rule key *<input
                    v-model="form.rule_key"
                    name="rule_key"
                    required
                    maxlength="100"
                    :readonly="editing"
                    :aria-invalid="!!fieldErrors.rule_key"
                    :aria-describedby="fieldErrors.rule_key ? 'rule-error-rule_key' : undefined"
                  /><small v-if="fieldErrors.rule_key" id="rule-error-rule_key">{{
                    fieldErrors.rule_key
                  }}</small></label
                >
                <dl>
                  <template v-if="source"
                    ><dt>Current version</dt>
                    <dd>{{ source.version }}</dd></template
                  >
                  <dt>{{ editing ? 'New version' : 'Initial version' }}</dt>
                  <dd>{{ source ? source.version + 1 : 1 }}</dd>
                </dl>
                <p v-if="editing" class="rule-editor__hint">The stable rule key is preserved.</p>
                <label
                  >Change reason<textarea
                    v-model="form.change_reason"
                    name="change_reason"
                    maxlength="10000"
                    rows="2"
                    :aria-invalid="!!fieldErrors.change_reason"
                    :aria-describedby="
                      fieldErrors.change_reason ? 'rule-error-change_reason' : undefined
                    "
                  /><small v-if="fieldErrors.change_reason" id="rule-error-change_reason">{{
                    fieldErrors.change_reason
                  }}</small>
                </label>
              </section>
            </aside>
          </fieldset>
          <footer class="rule-editor__actions">
            <p>
              {{
                editing
                  ? 'Changes are saved as a new version.'
                  : 'Creating this rule saves version 1.'
              }}
            </p>
            <button
              type="button"
              class="button button-secondary"
              :disabled="saving"
              @click="cancel"
            >
              Cancel</button
            ><button
              type="submit"
              class="button button-primary"
              :disabled="!canSave || !materialChanged || !contributions.allowed.value"
            >
              {{ saving ? 'Saving…' : editing ? 'Save new version' : 'Create business rule' }}
            </button>
          </footer>
        </form>
      </template>
      <RuleLinkSelector
        v-if="selector"
        :kind="selector"
        :selected="links[selector]"
        @close="selector = null"
        @apply="apply"
      /></div
  ></MarketplacePage>
</template>
<style scoped>
.rule-editor-banner :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.marketplace-page-frame :deep(.rule-editor-banner .domains-hero__actions) {
  padding-left: var(--space-5);
  border-left: var(--border-width) solid var(--entity-business-rule-color);
}
@media (max-width: 900px) {
  .marketplace-page-frame :deep(.rule-editor-banner .domains-hero__actions) {
    padding-left: 0;
    border-left: 0;
  }
}
.rule-editor {
  padding-bottom: var(--space-5);
}
.rule-editor__heading {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-block: var(--space-5);
}
.rule-editor__heading h1 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-page-heading);
}
.rule-editor__heading p,
.rule-editor__card > p {
  color: var(--fg-secondary);
  margin: var(--space-1) 0 0;
}
.rule-editor__badge {
  margin-left: auto;
  border-radius: var(--radius-pill);
  padding: var(--space-2) var(--space-4);
  background: var(--entity-business-rule-background);
  color: var(--entity-business-rule-color);
  white-space: nowrap;
}
.rule-editor__notice {
  padding: var(--space-3) var(--space-4);
  background: var(--entity-business-rule-background);
  color: var(--entity-business-rule-color);
  border-radius: var(--radius-md);
  margin-bottom: var(--space-4);
}
.rule-editor__fields {
  border: 0;
  padding: 0;
  margin: 0;
  display: grid;
  grid-template-columns: minmax(0, 2.15fr) minmax(0, 1fr);
  gap: var(--space-4);
}
.rule-editor__main,
.rule-editor__side {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.rule-editor__card,
.rule-editor__actions {
  background: var(--bg-surface);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-xs);
  padding: var(--space-4);
}
.rule-editor__card h2 {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  margin: 0 0 var(--space-3);
}
.rule-editor__card label {
  display: grid;
  gap: var(--space-1);
  margin-top: var(--space-3);
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-small);
}
.rule-editor__card input,
.rule-editor__card select,
.rule-editor__card textarea {
  width: 100%;
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  padding: var(--space-2) var(--space-3);
  font: inherit;
  font-weight: normal;
}
.rule-editor__card textarea {
  resize: vertical;
}
/* Disabled historical selectors retain readable theme colors instead of the browser's native gray. */
.rule-editor__card :deep(.app-select__trigger:disabled) {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
}
.rule-editor__card :deep(.app-select) {
  margin-top: var(--space-3);
}
/* The free-text language choice stays alongside its label, like the reference expression controls. */
.rule-editor__card label.rule-editor__language {
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  width: 70%;
  gap: var(--space-3);
}
.rule-editor__pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-4);
}
.rule-editor__card .rule-editor__expression {
  font-family: monospace;
}
.rule-editor__hint {
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
  margin-top: var(--space-2);
}
.rule-editor__card dl {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
  background: var(--bg-canvas);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
}
.rule-editor__card dd {
  margin: 0;
}
.rule-editor__actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
.rule-editor__actions p {
  flex: 1;
  margin: 0;
  color: var(--fg-secondary);
}
.rule-editor__error {
  color: var(--status-danger);
  background: var(--status-danger-bg);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  margin-block: var(--space-3);
  overflow-wrap: anywhere;
}
.rule-editor__card :is(input, select, textarea):focus-visible {
  /* Match other editor fields with a thin, closely fitted focus ring and a matching border. */
  border-color: var(--focus-ring);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 800px) {
  .rule-editor__fields {
    grid-template-columns: minmax(0, 1fr);
  }
  .rule-editor__heading,
  .rule-editor__actions {
    flex-wrap: wrap;
  }
  .rule-editor__actions p {
    flex-basis: 100%;
  }
  /* Narrow forms give the language field the full available width. */
  .rule-editor__card label.rule-editor__language {
    grid-template-columns: minmax(0, 1fr);
    width: 100%;
  }
  .rule-editor__pair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
