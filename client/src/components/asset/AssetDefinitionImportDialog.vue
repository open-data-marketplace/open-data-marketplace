<script setup lang="ts">
import { computed, ref, useId } from 'vue';
import { AlertTriangle } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import {
  importAssetDefinitions,
  previewAssetDefinitions,
  type AssetDefinitionPreview,
} from '../../services/assetDefinitions';

const props = defineProps<{ assetId: number; assetName: string }>();
const emit = defineEmits<{ close: []; imported: [updated: number] }>();
const id = useId();
const file = ref<File | null>(null);
const preview = ref<AssetDefinitionPreview | null>(null);
const pending = ref(false);
const error = ref('');
const page = ref(0);
const pageSize = 25;
const visibleRows = computed(
  () => preview.value?.rows.slice(page.value * pageSize, (page.value + 1) * pageSize) ?? [],
);

function selectFile(event: Event) {
  // Changing the attachment invalidates its previous review and confirmation token.
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null;
  preview.value = null;
  page.value = 0;
  error.value = '';
}
async function validate() {
  // The server checks every row and returns all errors before enabling confirmation.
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
    preview.value = await previewAssetDefinitions(props.assetId, file.value);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'The file could not be validated.';
  } finally {
    pending.value = false;
  }
}
async function save() {
  // Only a valid review can commit, and stale reviews must be validated again.
  if (!file.value || !preview.value?.token || pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    const result = await importAssetDefinitions(props.assetId, file.value, preview.value.token);
    emit('imported', result.updated);
  } catch (caught) {
    preview.value = null;
    error.value =
      caught instanceof Error
        ? caught.message
        : 'No definitions were imported. Please validate again.';
  } finally {
    pending.value = false;
  }
}
</script>

<template>
  <MarketplaceDialog
    title="Import definitions"
    :description="`Data asset · ${assetName}`"
    :busy="pending"
    wide
    @close="emit('close')"
  >
    <p>Upload an Excel workbook to update existing Data Asset definitions.</p>
    <div class="tag-notice">
      <strong>Required columns: global_asset_name, description</strong>
      <p>Keep the exported column headers and asset names unchanged.</p>
    </div>
    <p>
      Every row is checked before saving. If any row is invalid, no definitions are updated. Blank
      descriptions leave existing definitions unchanged.
    </p>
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
      <small :id="`${id}-help`"
        >.xlsx · One worksheet · Two columns · Up to 5 MB and 5,000 rows · Descriptions up to 1,000
        characters</small
      >
    </div>
    <div v-if="error || preview?.issues.length" class="tag-error" role="alert">
      <strong class="asset-workbook__error-heading"
        ><AlertTriangle aria-hidden="true" />Import blocked — no changes saved</strong
      >
      <p v-if="error">{{ error }}</p>
      <ul v-else>
        <li v-for="(issue, index) in preview?.issues" :key="index">
          <template v-if="issue.row">Row {{ issue.row }}: </template>{{ issue.message }}
        </li>
      </ul>
    </div>
    <section v-if="preview?.token" :aria-labelledby="`${id}-review`">
      <h3 :id="`${id}-review`">Review definitions</h3>
      <p role="status">
        {{ preview.changed }} changed · {{ preview.unchanged }} unchanged ·
        {{ preview.blank }} blank (preserved). Nothing has been saved yet.
      </p>
      <div class="asset-workbook__preview">
        <table>
          <thead>
            <tr>
              <th scope="col">Asset / Excel row</th>
              <th scope="col">Current definition</th>
              <th scope="col">Proposed definition</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visibleRows" :key="row.row">
              <th scope="row">
                {{ row.global_asset_name
                }}<small
                  >Row {{ row.row }} ·
                  {{ row.action === 'blank' ? 'Blank — preserved' : row.action }}</small
                >
              </th>
              <td>{{ row.current_description || 'No definition' }}</td>
              <td>{{ row.description || 'No definition' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav
        v-if="preview.rows.length > pageSize"
        class="tag-pagination"
        aria-label="Definition preview pages"
      >
        <button
          class="button button-secondary"
          type="button"
          :disabled="page === 0 || pending"
          @click="page--"
        >
          Previous
        </button>
        <span>Page {{ page + 1 }} of {{ Math.ceil(preview.rows.length / pageSize) }}</span>
        <button
          class="button button-secondary"
          type="button"
          :disabled="(page + 1) * pageSize >= preview.rows.length || pending"
          @click="page++"
        >
          Next
        </button>
      </nav>
    </section>
    <p v-if="pending" role="status">
      {{ preview?.token ? 'Importing definitions…' : 'Validating every row…' }}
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
        :disabled="pending || !preview.changed"
        @click="save"
      >
        Import {{ preview.changed }} definitions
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

<style scoped src="./asset-workbook.css"></style>
