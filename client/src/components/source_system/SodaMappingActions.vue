<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import { ApiError } from '../../services/auth';
import {
  getSodaImportPreview,
  previewSodaReconciliation,
  retireSodaChecks,
} from '../../services/sodaMappings';
import type { SodaImportPreview } from '../../services/generated/soda_import_preview';
import type { SodaDatasourceOption } from '../../services/generated/soda_datasource_option';
import type { SodaReconciliationPreview } from '../../services/generated/soda_reconciliation_preview';

const props = defineProps<{
  sourceId: number;
  sources: SodaDatasourceOption[];
  enabled: boolean;
}>();
const previewId = ref('');
const preview = ref<SodaImportPreview>();
const previewLoading = ref(false);
const previewError = ref('');
const visibleChecks = ref(50);
let previewRevision = 0;
const reconcileId = ref('');
const reconciliation = ref<SodaReconciliationPreview>();
const reconciliationLoading = ref(false);
const reconciliationError = ref('');
const retiredCount = ref<number>();
const retiring = ref(false);
const visibleMissing = ref(50);
let reconcileRevision = 0;
const skipReasons: Record<string, string> = {
  asset_match_ambiguous: 'Asset match is ambiguous',
  asset_missing: 'Table or view not found',
  catalog_identity_mismatch: 'Dataset is outside the mapped catalog',
  column_missing: 'Column not found',
  dataset_identity_missing: 'Dataset could not be resolved',
  dataset_identity_invalid: 'Dataset path is invalid',
  unsupported_scope: 'Check scope is unsupported',
  evaluation_missing: 'No evaluation available',
  evaluation_incomplete_or_unsupported: 'Evaluation is incomplete or unsupported',
};
const newEvaluations = computed(
  () => preview.value?.checks.filter((check) => check.evaluation === 'new').length ?? 0,
);
const alreadyImported = computed(
  () =>
    preview.value?.checks.filter((check) => check.evaluation === 'already_imported').length ?? 0,
);
// Keep the panel associated with the exact saved mapping the operator chose.
async function togglePreview(id: string) {
  if (reconcileId.value) void toggleReconciliation(reconcileId.value);
  const current = ++previewRevision;
  const wasOpen = previewId.value === id;
  previewId.value = wasOpen ? '' : id;
  preview.value = undefined;
  previewError.value = '';
  previewLoading.value = !wasOpen;
  visibleChecks.value = 50;
  if (wasOpen) return;
  try {
    const result = await getSodaImportPreview(props.sourceId, id);
    if (current === previewRevision) preview.value = result;
  } catch (caught) {
    if (current === previewRevision)
      previewError.value =
        caught instanceof ApiError ? caught.message : 'Unable to preview this import. Try again.';
  } finally {
    if (current === previewRevision) previewLoading.value = false;
  }
}
// Changing the selected catalog invalidates any older review and confirmation.
async function toggleReconciliation(id: string) {
  const current = ++reconcileRevision;
  const wasOpen = reconcileId.value === id;
  reconcileId.value = wasOpen ? '' : id;
  reconciliation.value = undefined;
  reconciliationError.value = '';
  retiredCount.value = undefined;
  visibleMissing.value = 50;
  reconciliationLoading.value = !wasOpen;
  if (wasOpen) return;
  if (previewId.value) {
    previewId.value = '';
    previewRevision += 1;
  }
  try {
    const result = await previewSodaReconciliation(props.sourceId, id);
    if (current === reconcileRevision) reconciliation.value = result;
  } catch (caught) {
    if (current === reconcileRevision)
      reconciliationError.value =
        caught instanceof ApiError ? caught.message : 'Unable to reconcile this catalog.';
  } finally {
    if (current === reconcileRevision) reconciliationLoading.value = false;
  }
}
// A second, explicit decision applies only to the complete inventory the operator reviewed.
async function retireMissing() {
  const reviewed = reconciliation.value;
  const id = reconcileId.value;
  const current = reconcileRevision;
  if (retiring.value || !reviewed?.complete_inventory || !reviewed.confirmation || !id) return;
  if (
    !(await confirmAction(
      'Retire these missing Soda checks? Their evaluation history and Business Rule links are retained.',
      'Retire checks',
    ))
  )
    return;
  if (current !== reconcileRevision) return;
  retiring.value = true;
  reconciliationError.value = '';
  try {
    const result = await retireSodaChecks(props.sourceId, id, {
      confirmation: reviewed.confirmation,
    });
    if (current === reconcileRevision) retiredCount.value = result.retired_count;
  } catch (caught) {
    if (current === reconcileRevision)
      reconciliationError.value =
        caught instanceof ApiError
          ? caught.message
          : 'Unable to retire checks. Run reconciliation again.';
  } finally {
    if (current === reconcileRevision) reconciliation.value = undefined;
    retiring.value = false;
  }
}
watch([() => props.sources, () => props.enabled], () => {
  if (previewId.value) void togglePreview(previewId.value);
  if (reconcileId.value) void toggleReconciliation(reconcileId.value);
});
</script>

<template>
  <slot
    v-bind="{ enabled, previewId, reconcileId, retiring, togglePreview, toggleReconciliation }"
  />
  <section
    v-if="previewId"
    :id="'soda-import-preview-' + previewId"
    class="soda-preview"
    :aria-labelledby="'soda-import-preview-heading-' + previewId"
  >
    <h3 :id="'soda-import-preview-heading-' + previewId">Import preview</h3>
    <p>{{ sources.find((source) => source.id === previewId)?.catalog_name }}</p>
    <p v-if="previewLoading" role="status">Reading Soda checks…</p>
    <p v-else-if="previewError" role="alert">{{ previewError }}</p>
    <template v-else-if="preview">
      <p v-if="!preview.checks.length" role="status">No Soda checks found for this catalog.</p>
      <template v-else>
        <p role="status">
          {{ preview.checks.length }} checks found · {{ newEvaluations }} new ·
          {{ alreadyImported }} already imported ·
          {{ preview.checks.length - newEvaluations - alreadyImported }} skipped · No changes saved
        </p>
        <MarketplaceTableSurface label="Soda check import decisions" compact>
          <thead>
            <tr>
              <th scope="col">Soda check</th>
              <th scope="col">Marketplace asset</th>
              <th scope="col">Evaluation</th>
              <th scope="col">Business Rule links</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(check, index) in preview.checks.slice(0, visibleChecks)" :key="index">
              <td>{{ check.name }}</td>
              <td class="soda-preview__path">{{ check.asset_path ?? '—' }}</td>
              <td>
                <MarketplaceStatusBadge
                  v-if="check.evaluation === 'new'"
                  label="New evaluation"
                  tone="success"
                />
                <MarketplaceStatusBadge
                  v-else-if="check.evaluation === 'already_imported'"
                  label="Already imported"
                  tone="neutral"
                />
                <template v-else>{{ skipReasons[check.reason ?? ''] ?? 'Skipped' }}</template>
              </td>
              <td>
                <div v-if="check.new_rule_links">{{ check.new_rule_links }} new</div>
                <div v-if="check.existing_rule_links">
                  {{ check.existing_rule_links }} already linked
                </div>
                <div v-if="check.unavailable_rules">
                  {{ check.unavailable_rules }} mapped
                  {{ check.unavailable_rules === 1 ? 'Business Rule' : 'Business Rules' }}
                  unavailable
                </div>
                <template
                  v-if="
                    !check.new_rule_links && !check.existing_rule_links && !check.unavailable_rules
                  "
                  >—</template
                >
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <button
          v-if="visibleChecks < preview.checks.length"
          type="button"
          class="secondary-button"
          @click="visibleChecks += 50"
        >
          Show more checks
        </button>
      </template>
    </template>
  </section>
  <section
    v-if="reconcileId"
    :id="'soda-reconciliation-' + reconcileId"
    class="soda-preview"
    aria-labelledby="soda-reconciliation-heading"
  >
    <h3 id="soda-reconciliation-heading">Reconcile checks</h3>
    <p>{{ sources.find((source) => source.id === reconcileId)?.catalog_name }}</p>
    <p v-if="reconciliationLoading" role="status">Reading the Soda inventory…</p>
    <p v-else-if="reconciliationError" role="alert">{{ reconciliationError }}</p>
    <p v-else-if="retiredCount !== undefined" role="status">
      {{ retiredCount }} {{ retiredCount === 1 ? 'check retired' : 'checks retired' }}.
    </p>
    <template v-else-if="reconciliation">
      <p v-if="!reconciliation.missing_checks.length" role="status">No missing checks found.</p>
      <template v-else>
        <p role="status">
          {{ reconciliation.missing_checks.length }}
          {{
            reconciliation.complete_inventory
              ? 'missing from the Soda inventory. Review these checks before retiring them.'
              : 'missing from this snapshot. Retirement requires a complete live inventory.'
          }}
        </p>
        <MarketplaceTableSurface label="Checks missing from Soda" compact>
          <thead>
            <tr>
              <th scope="col">Check</th>
              <th scope="col">Marketplace Asset</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="check in reconciliation.missing_checks.slice(0, visibleMissing)"
              :key="check.id"
            >
              <td>{{ check.name }}</td>
              <td>{{ check.asset_path }}</td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <div class="soda-mapping__result-actions">
          <button
            v-if="visibleMissing < reconciliation.missing_checks.length"
            type="button"
            class="secondary-button"
            @click="visibleMissing += 50"
          >
            Show more checks
          </button>
          <button
            v-if="reconciliation.complete_inventory && reconciliation.confirmation"
            type="button"
            class="secondary-button"
            :disabled="retiring"
            @click="retireMissing"
          >
            {{ retiring ? 'Verifying inventory…' : 'Retire missing checks' }}
          </button>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.soda-preview {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin-top: var(--space-4);
  padding: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}
.soda-preview__path {
  overflow-wrap: anywhere;
}
.soda-preview > p {
  margin: 0;
}
.soda-mapping__result-actions > button {
  margin-inline-end: var(--space-2);
}
</style>
