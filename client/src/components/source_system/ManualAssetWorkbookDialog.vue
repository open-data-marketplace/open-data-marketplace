<script setup lang="ts">
import { computed, ref, useId } from 'vue';
import { AlertTriangle } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import { importManualWorkbook, previewManualWorkbook } from '../../services/manualAssetWorkbook';
import type { ManualWorkbookPreview } from '../../services/generated/manual_workbook_preview';
import type { ManualWorkbookResult } from '../../services/generated/manual_workbook_result';

const props = defineProps<{ sourceCode: string; sourceName: string }>();
const emit = defineEmits<{ close: []; imported: [result: ManualWorkbookResult] }>();
const id = useId();
const file = ref<File | null>(null);
const preview = ref<ManualWorkbookPreview | null>(null);
const pending = ref(false);
const error = ref('');
const page = ref(0);
const pageSize = 25;
// The same pagination applies to long error lists and workbook previews.
const issues = computed(() => preview.value?.issues ?? []);
const rows = computed(() => preview.value?.rows ?? []);
const pageCount = computed(() => Math.ceil((issues.value.length || rows.value.length) / pageSize));
const visibleIssues = computed(() =>
  issues.value.slice(page.value * pageSize, (page.value + 1) * pageSize),
);
const visibleRows = computed(() =>
  rows.value.slice(page.value * pageSize, (page.value + 1) * pageSize),
);
const changes = computed(() => (preview.value?.created ?? 0) + (preview.value?.updated ?? 0));
const fields: Record<string, string> = {
  description: 'Description',
  data_type: 'Data type',
  nullable: 'Nullable',
  ordinal_position: 'Ordinal position',
};

function selectFile(event: Event) {
  // A replacement workbook always needs a new review.
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null;
  preview.value = null;
  page.value = 0;
  error.value = '';
}

async function validate() {
  // Keep the attachment available while the user reviews or corrects validation issues.
  if (!file.value || pending.value) return;
  error.value = '';
  preview.value = null;
  page.value = 0;
  if (!file.value.name.toLowerCase().endsWith('.xlsx') || file.value.size > 5 * 1024 * 1024) {
    error.value = 'Choose an .xlsx workbook no larger than 5 MB.';
    return;
  }
  pending.value = true;
  try {
    preview.value = await previewManualWorkbook(props.sourceCode, file.value);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'The workbook could not be validated.';
  } finally {
    pending.value = false;
  }
}

async function confirm() {
  // A stale review returns to validation with the selected file still available.
  if (!file.value || !preview.value?.token || pending.value || !changes.value) return;
  pending.value = true;
  error.value = '';
  try {
    emit('imported', await importManualWorkbook(props.sourceCode, file.value, preview.value.token));
  } catch (caught) {
    preview.value = null;
    error.value = caught instanceof Error ? caught.message : 'Validate the workbook again.';
  } finally {
    pending.value = false;
  }
}
</script>

<template>
  <MarketplaceDialog
    title="Upload asset metadata"
    :description="`Manual Source system · ${sourceName}`"
    :busy="pending"
    wide
    @close="emit('close')"
  >
    <p>Use the Excel template to add or update Tables, Views and Columns for this source.</p>
    <div class="tag-notice">
      <strong>Workbook requirements</strong>
      <p>Keep the seven template headers. Each Column needs a parent Table or View.</p>
      <p>Blank metadata cells preserve existing values. Omitted Assets stay as they are.</p>
    </div>
    <div class="asset-workbook__file">
      <label :for="id">Excel workbook</label>
      <input
        :id="id"
        type="file"
        accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        :disabled="pending"
        :aria-describedby="`${id}-help`"
        @change="selectFile"
      />
      <small :id="`${id}-help`">.xlsx · One Assets worksheet · Up to 5 MB and 5,000 rows</small>
    </div>
    <div v-if="error || issues.length" class="tag-error" role="alert">
      <strong class="asset-workbook__error-heading">
        <AlertTriangle aria-hidden="true" />Import blocked. No changes saved.
      </strong>
      <p v-if="error">{{ error }}</p>
      <template v-else>
        <p>
          Correct {{ issues.length === 1 ? 'this issue' : 'these issues' }} and validate the
          workbook again.
        </p>
        <ul>
          <li v-for="(issue, index) in visibleIssues" :key="index">
            <template v-if="issue.row">Row {{ issue.row }} · </template>{{ issue.message }}
          </li>
        </ul>
      </template>
    </div>
    <section v-if="preview?.token" :aria-labelledby="`${id}-review`">
      <h3 :id="`${id}-review`">Review changes</h3>
      <p role="status">
        {{ preview.created ?? 0 }} to create · {{ preview.updated ?? 0 }} to update ·
        {{ preview.unchanged ?? 0 }} unchanged. Nothing has been saved yet.
      </p>
      <div class="asset-workbook__preview">
        <table>
          <thead>
            <tr>
              <th scope="col">Asset / Excel row</th>
              <th scope="col">Changes</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visibleRows" :key="row.row">
              <th scope="row">
                {{ row.global_asset_name }}
                <small>Row {{ row.row }} · {{ row.asset_type }} · {{ row.action }}</small>
              </th>
              <td>
                <ul v-if="row.changes.length">
                  <li v-for="change in row.changes" :key="change.field">
                    {{ fields[change.field] ?? change.field }}:
                    <template v-if="row.action === 'update'"
                      >{{ change.before ?? 'Unset' }} →
                    </template>
                    {{ change.after ?? 'Unset' }}
                  </li>
                </ul>
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <nav v-if="pageCount > 1" class="tag-pagination" aria-label="Workbook review pages">
      <button
        class="button button-secondary"
        type="button"
        :disabled="page === 0 || pending"
        @click="page--"
      >
        Previous
      </button>
      <span>Page {{ page + 1 }} of {{ pageCount }}</span>
      <button
        class="button button-secondary"
        type="button"
        :disabled="page + 1 >= pageCount || pending"
        @click="page++"
      >
        Next
      </button>
    </nav>
    <p v-if="pending" role="status">
      {{ preview?.token ? 'Importing Assets…' : 'Validating every row…' }}
    </p>
    <template #footer>
      <button
        class="button button-secondary"
        type="button"
        :disabled="pending"
        @click="emit('close')"
      >
        Cancel
      </button>
      <button
        v-if="preview?.token"
        class="button button-primary"
        type="button"
        :disabled="pending || !changes"
        @click="confirm"
      >
        Import {{ changes }} {{ changes === 1 ? 'Asset' : 'Assets' }}
      </button>
      <button
        v-else
        class="button button-primary"
        type="button"
        :disabled="pending || !file"
        @click="validate"
      >
        Validate file
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped src="../asset/asset-workbook.css"></style>
