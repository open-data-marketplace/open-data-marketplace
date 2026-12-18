<script setup lang="ts">
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, nextTick, ref, watch } from 'vue';
import { Check, CircleCheck, FileSpreadsheet, Info } from '@lucide/vue';
import { useGlossaryExcelImport } from '../../composables/useGlossaryExcelImport';
import type { CommitResult } from '../../services/glossaryExcel';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import ExcelUploadStep from './ExcelUploadStep.vue';
import ExcelImportResultsTable from './ExcelImportResultsTable.vue';
import '../shared/editor-form.css';
const props = defineProps<{ glossaryId: number; glossaryName: string }>();
const emit = defineEmits<{ close: []; completed: [result: CommitResult] }>();
const {
  step,
  file,
  options,
  session,
  result,
  completedAt,
  busy,
  downloading,
  error,
  unavailable,
  owners,
  blocked,
  loadOptions,
  chooseFile,
  upload,
  page,
  remediate,
  commit,
  download,
  replace,
} = useGlossaryExcelImport(props.glossaryId, (receipt) => emit('completed', receipt));
const heading = ref<HTMLElement | null>(null);
const steps = ['Upload', 'Validate', 'Review', 'Complete'];
const summary = computed(() =>
  session.value
    ? [
        { label: 'New', count: session.value.summary.new, tone: 'info' },
        { label: 'Updated', count: session.value.summary.updated, tone: 'success' },
        { label: 'Unchanged', count: session.value.summary.unchanged, tone: 'neutral' },
        {
          label: 'Errors',
          count: session.value.summary.invalid + session.value.summary.conflict,
          tone:
            session.value.summary.invalid + session.value.summary.conflict ? 'danger' : 'success',
        },
      ]
    : [],
);
const completionDate = computed(() =>
  completedAt.value
    ? new Date(completedAt.value).toLocaleString(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : null,
);
watch(step, async () => {
  // Announce step changes and keep keyboard users at the new step heading, not a removed footer action.
  await nextTick();
  heading.value?.focus();
});
async function review() {
  // Begin review on the first server page, keeping aggregate counts and proposed changes in sync.
  if (blocked.value || busy.value || !session.value?.summary.total) return;
  await page(0);
  if (!error.value) step.value = 2;
}
const draftGuard = useUnsavedChanges(
  () => ({
    file: file.value ? [file.value.name, file.value.size, file.value.lastModified] : null,
    step: step.value,
    session: session.value?.id,
  }),
  { ready: () => !result.value, busy: () => busy.value },
);
</script>
<template>
  <MarketplaceDialog
    entity-type="business_term"
    class="excel-import-dialog"
    title="Import business terms"
    :description="glossaryName"
    :busy="busy"
    wide
    @close="draftGuard.run(() => emit('close'))"
  >
    <ol class="excel-import-steps" aria-label="Import progress">
      <li
        v-for="(label, index) in steps"
        :key="label"
        :aria-current="step === index ? 'step' : undefined"
        :class="{ 'excel-import-steps__done': index < step }"
      >
        <span
          ><Check v-if="index < step" aria-hidden="true" /><template v-else>{{
            index + 1
          }}</template></span
        >{{ label }}
      </li>
    </ol>
    <h3 ref="heading" class="excel-import-heading" tabindex="-1">
      {{
        ['Choose your workbook', 'Validate business terms', 'Review changes', 'Import complete'][
          step
        ]
      }}
    </h3>
    <p v-if="error" class="excel-import-error" role="alert">{{ error }}</p>
    <div v-if="busy" class="excel-import-progress" role="status" aria-live="polite">
      <progress aria-label="Import operation in progress" /><span>{{
        step === 0
          ? 'Loading upload settings…'
          : step === 1 && !session
            ? 'Uploading and validating the complete workbook…'
            : step === 2
              ? 'Applying the reviewed import…'
              : 'Refreshing validation…'
      }}</span>
    </div>
    <ExcelUploadStep
      v-if="step === 0"
      :file="file"
      :options="options"
      :busy="busy"
      :downloading="downloading"
      @choose="chooseFile"
      @template="download('template')"
      @retry="loadOptions"
    />
    <template v-if="(step === 1 || step === 2) && session">
      <div class="excel-import-summary" aria-label="Import summary">
        <div
          v-for="item in summary"
          :key="item.label"
          :class="`excel-import-summary--${item.tone}`"
        >
          <strong>{{ item.count.toLocaleString() }}</strong
          ><span>{{ item.label }}</span>
        </div>
      </div>
      <p v-if="step === 1" class="excel-import-note">
        {{ session.filename }} · Changes are staged only. Resolve errors before continuing.
        Conflicts require a fresh export.
      </p>
      <p v-else class="excel-import-confirmation">
        <Info aria-hidden="true" />Review the changes carefully. Importing will update the glossary
        and record the changes in the audit history.
      </p>
      <ExcelImportResultsTable
        :session="session"
        :review="step === 2"
        :busy="busy"
        :unavailable="unavailable"
        :owners="owners"
        :save="remediate"
        @page="page"
      />
      <p v-if="step === 2" class="excel-import-note">
        Published → Draft saves a separate working draft; it does not unpublish the current public
        revision. Owners are identified by email.
      </p>
      <p class="excel-import-note">
        Review session expires {{ new Date(session.expires_at).toLocaleString() }}.
      </p>
    </template>
    <section
      v-if="step === 3 && result"
      class="excel-import-complete"
      aria-label="Import successful"
    >
      <CircleCheck aria-hidden="true" />
      <h3>Business terms imported successfully</h3>
      <p>Your glossary is up to date. The changes have been recorded in the audit history.</p>
      <dl>
        <div>
          <dt>Created</dt>
          <dd>{{ result.created }}</dd>
        </div>
        <div>
          <dt>Updated</dt>
          <dd>{{ result.updated }}</dd>
        </div>
        <div>
          <dt>Unchanged</dt>
          <dd>{{ result.unchanged }}</dd>
        </div>
      </dl>
      <p v-if="completionDate">Completed {{ completionDate }}</p>
      <p v-else>Completion confirmed by the server. The timestamp is temporarily unavailable.</p>
      <small>Audit reference: {{ result.audit_reference }}</small>
    </section>
    <template #footer>
      <template v-if="step !== 3"
        ><button
          type="button"
          class="tag-button"
          :disabled="busy"
          @click="draftGuard.run(() => emit('close'))"
        >
          Cancel</button
        ><button
          v-if="step === 1"
          type="button"
          class="tag-button"
          :disabled="busy"
          @click="replace"
        >
          Upload corrected workbook</button
        ><button
          v-if="step === 2"
          type="button"
          class="tag-button"
          :disabled="busy"
          @click="step = 1"
        >
          Back to validation</button
        ><button
          v-if="session"
          type="button"
          class="tag-button"
          :disabled="busy || downloading || unavailable"
          @click="download('errors')"
        >
          {{ downloading ? 'Downloading…' : 'Download errors' }}
        </button></template
      >
      <button
        v-if="step === 0"
        type="button"
        class="tag-button tag-button--primary"
        :disabled="!file || busy || !options || unavailable"
        @click="upload"
      >
        <FileSpreadsheet aria-hidden="true" />Continue
      </button>
      <button
        v-else-if="step === 1"
        type="button"
        class="tag-button tag-button--primary"
        :disabled="busy || blocked || !session?.summary.total"
        @click="review"
      >
        Review changes
      </button>
      <button
        v-else-if="step === 2"
        type="button"
        class="tag-button tag-button--primary"
        :disabled="busy || blocked"
        @click="commit"
      >
        {{ busy ? 'Importing…' : 'Import changes' }}
      </button>
      <button
        v-else
        type="button"
        class="tag-button tag-button--primary"
        @click="draftGuard.run(() => emit('close'))"
      >
        Return to glossary
      </button>
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
.excel-import-dialog {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.excel-import-dialog :deep(.tag-dialog__body) {
  flex: 1;
}
.excel-import-dialog :deep(.tag-dialog__heading) {
  padding-bottom: var(--space-4);
}
.excel-import-dialog :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.excel-import-dialog :deep(.tag-button--primary) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}
.excel-import-dialog :deep(.tag-button--primary svg) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.excel-import-steps {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin: 0;
  padding: 0 0 var(--space-4);
  list-style: none;
  border-bottom: var(--border-width) solid var(--border-default);
}
.excel-import-steps li {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.excel-import-steps li > span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-6);
  height: var(--space-6);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.excel-import-steps li[aria-current],
.excel-import-steps .excel-import-steps__done {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.excel-import-steps li[aria-current] > span {
  background: var(--action-bg);
  color: var(--action-text);
}
.excel-import-steps svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.excel-import-heading {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.excel-import-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}
.excel-import-summary > div {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--font-size-small);
}
.excel-import-summary strong {
  font-size: var(--font-size-section-title);
  line-height: var(--line-height-heading);
}
.excel-import-summary--info {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.excel-import-summary--success {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.excel-import-summary--neutral {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.excel-import-summary--danger,
.excel-import-error {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.excel-import-error {
  margin: 0;
  padding: var(--space-3);
  border-radius: var(--radius-md);
}
.excel-import-note {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.excel-import-confirmation {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  margin: 0;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-small);
}
.excel-import-confirmation svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.excel-import-progress {
  display: grid;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.excel-import-progress progress {
  width: 100%;
  accent-color: var(--link-color);
}
.excel-import-complete {
  display: grid;
  justify-items: center;
  gap: var(--space-4);
  padding: var(--space-5) 0;
  text-align: center;
}
.excel-import-complete > svg {
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  color: var(--status-success);
}
.excel-import-complete h3,
.excel-import-complete p {
  margin: 0;
}
.excel-import-complete p,
.excel-import-complete small {
  color: var(--fg-secondary);
}
.excel-import-complete dl {
  display: grid;
  width: 100%;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
}
.excel-import-complete dl > div {
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  color: var(--status-success);
}
.excel-import-complete dd {
  margin: var(--space-1) 0 0;
  font-size: var(--font-size-section-title);
  font-weight: var(--font-weight-semibold);
}
@media (max-width: 640px) {
  .excel-import-dialog {
    width: 100vw;
    max-width: none;
    height: 100dvh;
    max-height: none;
    margin: 0;
    border-radius: 0;
  }
  .excel-import-dialog :deep(.tag-dialog__heading),
  .excel-import-dialog :deep(.tag-dialog__footer) {
    padding: var(--space-4);
  }
  .excel-import-dialog :deep(.tag-dialog__body) {
    padding-inline: var(--space-4);
  }
  .excel-import-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .excel-import-steps {
    gap: var(--space-1);
  }
  .excel-import-steps li {
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--font-size-caption);
  }
}
</style>
