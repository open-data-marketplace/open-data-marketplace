<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, ref } from 'vue';
import { Landmark, ShieldCheck } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import AppSelect from '../shared/AppSelect.vue';
import UserSelect from '../shared/UserSelect.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  createCDE,
  updateCDE,
  searchCDETerms,
  CDEValidationError,
  cdeLabel,
  cdeStatusTone,
  type CDE,
  type CDECreate,
  type CDEOptions,
} from '../../services/criticalDataElements';
import '../shared/editor-form.css';
import './cde.css';
const props = defineProps<{ row?: CDE; options: CDEOptions; people?: Map<number, string> }>();
const emit = defineEmits<{ close: []; saved: [row: CDE] }>();
// Edit state is isolated from the displayed record until the server confirms the transaction.
const termId = ref<number | null>(props.row?.business_term_id ?? null);
const scope = ref(props.row?.is_enterprise ? 'enterprise' : 'domain');
const domainId = ref<number | null>(props.row?.data_domain_id ?? null);
const criticality = ref<CDECreate['criticality']>(props.row?.criticality ?? 'HIGH');
const ownerId = ref<number | null>(props.row?.owner_id ?? null);
const stewardId = ref<number | null>(props.row?.steward_id ?? null);
const reviewDate = ref(props.row?.review_date ?? '');
const justification = ref(props.row?.justification ?? '');
const impact = ref(props.row?.business_impact ?? '');
const busy = ref(false);
const error = ref('');
const fields = ref<Record<string, string>>({});
const criticalities = ['MEDIUM', 'HIGH', 'CRITICAL'].map((value) => ({
  value: value as CDECreate['criticality'],
  label: cdeLabel(value),
}));
const domainOptions = computed(() =>
  props.options.domains.map((d) => ({ value: d.id, label: d.name })),
);
const valid = computed(
  () =>
    termId.value &&
    justification.value.trim() &&
    (scope.value === 'enterprise' ? props.options.enterprise : domainId.value),
);
function personOptions(id: number | null) {
  // Existing accountability remains identifiable even when not among current search results.
  return [
    { value: null, label: 'Not assigned' },
    ...(id === null ? [] : [{ value: id, label: props.people?.get(id) ?? `User #${id}` }]),
  ];
}
async function save() {
  if (!(await contributions.check())) return;
  // Lifecycle and immutable scope fields are excluded from every normal edit payload.
  if (busy.value || !valid.value) return;
  busy.value = true;
  error.value = '';
  fields.value = {};
  const data = {
    criticality: criticality.value,
    justification: justification.value.trim(),
    business_impact: impact.value.trim() || null,
    owner_id: ownerId.value,
    steward_id: stewardId.value,
    review_date: reviewDate.value || null,
  };
  try {
    const saved = props.row
      ? await updateCDE(props.row, data)
      : await createCDE({
          ...data,
          business_term_id: termId.value!,
          data_domain_id: scope.value === 'enterprise' ? null : domainId.value,
        });
    draftGuard.markSaved();
    emit('saved', saved);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to save the CDE.';
    if (caught instanceof CDEValidationError) fields.value = caught.fields;
  } finally {
    busy.value = false;
  }
}
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({
    term: termId.value,
    scope: scope.value,
    domain: domainId.value,
    criticality: criticality.value,
    owner: ownerId.value,
    steward: stewardId.value,
    review: reviewDate.value,
    justification: justification.value,
    impact: impact.value,
  }),
  { ready: () => true, busy: () => busy.value },
);
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('critical_data_element', () => ({
  resourceId: props.row?.id,
  domainId: scope.value === 'domain' ? domainId.value || undefined : undefined,
}));
</script>
<template>
  <MarketplaceDialog
    entity-type="critical_data_element"
    :title="row ? 'Edit Critical Data Element' : 'Designate Critical Data Element'"
    description="Assign a governance designation to an existing business term"
    wide
    :busy="busy"
    @close="draftGuard.run(() => emit('close'))"
  >
    <ContributionNotice :message="contributions.message.value" />
    <form id="cde-form" class="cde-form" @submit.prevent="save">
      <section class="cde-form-section">
        <span class="cde-step">1</span>
        <div>
          <h3>Business term</h3>
          <p v-if="row" class="cde-readonly">
            {{ row.business_term.name }} <small>Business Term cannot be changed.</small>
          </p>
          <AppSelect
            size="compact"
            v-else
            id="cde-term"
            v-model="termId"
            label="Business term"
            :options="[]"
            :remote-search="searchCDETerms"
            searchable
            required
            :disabled="busy"
            :error="fields.business_term_id"
            helper-text="Definitions are managed in the Business Glossary."
          />
        </div>
      </section>
      <section class="cde-form-section">
        <span class="cde-step">2</span>
        <div>
          <h3>Designation scope</h3>
          <p v-if="row" class="cde-readonly">
            {{
              row.is_enterprise
                ? 'Enterprise CDE · All domains'
                : `Domain CDE · ${row.data_domain?.name}`
            }}<small>Scope and Data Domain cannot be changed.</small>
          </p>
          <template v-else
            ><div class="cde-scope-options" role="radiogroup" aria-label="Designation scope">
              <label :class="{ selected: scope === 'domain' }"
                ><input v-model="scope" type="radio" value="domain" :disabled="busy" /><Landmark
                  aria-hidden="true"
                /><span
                  ><strong>Domain CDE</strong
                  ><small>Governed by a specific data domain</small></span
                ></label
              >
              <label :class="{ selected: scope === 'enterprise' }"
                ><input
                  v-model="scope"
                  type="radio"
                  value="enterprise"
                  :disabled="busy || !options.enterprise"
                /><ShieldCheck aria-hidden="true" /><span
                  ><strong>Enterprise CDE</strong
                  ><small>All domains · Administrators only</small></span
                ></label
              >
            </div>
            <AppSelect
              size="compact"
              v-if="scope === 'domain'"
              id="cde-domain"
              v-model="domainId"
              label="Data domain"
              :options="domainOptions"
              searchable
              required
              :disabled="busy"
              :error="fields.data_domain_id"
            />
          </template>
        </div>
      </section>
      <section class="cde-form-section">
        <span class="cde-step">3</span>
        <div class="cde-form-grid">
          <AppSelect
            size="compact"
            id="cde-criticality"
            v-model="criticality"
            label="Criticality"
            :options="criticalities"
            required
            :disabled="busy"
            :error="fields.criticality"
          />
          <div class="glossary-form-field">
            <label>Status</label>
            <div>
              <MarketplaceStatusBadge
                :label="cdeLabel(row?.status ?? 'PROPOSED')"
                :tone="cdeStatusTone(row?.status ?? 'PROPOSED')"
              />
            </div>
            <small>Approval is a separate action.</small>
          </div>
        </div>
      </section>
      <section class="cde-form-section">
        <span class="cde-step">4</span>
        <div class="cde-form-grid cde-governance-fields">
          <UserSelect
            size="compact"
            id="cde-owner"
            v-model="ownerId"
            label="Business owner"
            :options="personOptions(ownerId)"
            :disabled="busy"
            :error="fields.owner_id"
          />
          <UserSelect
            size="compact"
            id="cde-steward"
            v-model="stewardId"
            label="Data steward"
            :options="personOptions(stewardId)"
            :disabled="busy"
            :error="fields.steward_id"
          />
          <div class="glossary-form-field">
            <label for="cde-review">Review date</label
            ><input
              id="cde-review"
              v-model="reviewDate"
              class="glossary-form-control"
              type="date"
              :disabled="busy"
              :aria-invalid="!!fields.review_date"
              :aria-describedby="fields.review_date ? 'cde-review-error' : undefined"
            /><small v-if="fields.review_date" id="cde-review-error" class="cde-error">{{
              fields.review_date
            }}</small>
          </div>
        </div>
      </section>
      <section class="cde-form-section">
        <span class="cde-step">5</span>
        <div class="cde-form-grid">
          <div class="glossary-form-field">
            <label for="cde-justification">Justification *</label
            ><textarea
              id="cde-justification"
              v-model="justification"
              required
              maxlength="10000"
              class="glossary-form-control glossary-form-control--textarea"
              :disabled="busy"
              :aria-invalid="!!fields.justification"
              :aria-describedby="fields.justification ? 'cde-justification-error' : undefined"
              placeholder="Why is this Business Term critical?"
            /><small>{{ justification.length }}/10000</small
            ><small v-if="fields.justification" id="cde-justification-error" class="cde-error">{{
              fields.justification
            }}</small>
          </div>
          <div class="glossary-form-field">
            <label for="cde-impact">Business impact</label
            ><textarea
              id="cde-impact"
              :aria-invalid="!!fields.business_impact"
              :aria-describedby="fields.business_impact ? 'cde-impact-error' : undefined"
              v-model="impact"
              maxlength="10000"
              class="glossary-form-control glossary-form-control--textarea"
              :disabled="busy"
              placeholder="Consequences of inaccurate or unavailable information"
            /><small>{{ impact.length }}/10000</small
            ><small v-if="fields.business_impact" id="cde-impact-error" class="cde-error">{{
              fields.business_impact
            }}</small>
          </div>
        </div>
      </section>
      <p v-if="error" role="alert" class="tag-error">{{ error }}</p>
    </form>
    <template #footer
      ><small class="cde-footer-note"
        >Enterprise designations require administrator permissions.</small
      ><button class="tag-button" :disabled="busy" @click="draftGuard.run(() => emit('close'))">
        Cancel</button
      ><button
        form="cde-form"
        type="submit"
        class="tag-button tag-button--primary"
        :disabled="busy || !valid || !contributions.allowed.value"
      >
        {{ busy ? 'Saving…' : row ? 'Save changes' : 'Save as proposed' }}
      </button></template
    >
  </MarketplaceDialog>
</template>
