<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import type { RowPatch, RowResult } from '../../services/glossaryExcel';
import type { UserIdentity } from '../../services/auth';
import BusinessTermStatusBadge from '../business_term/BusinessTermStatusBadge.vue';
const props = defineProps<{
  row: RowResult;
  review: boolean;
  busy: boolean;
  unavailable: boolean;
  owners: UserIdentity[];
  save: (rowId: number, patch: RowPatch) => Promise<boolean>;
}>();
const editing = ref(false);
const editor = ref<HTMLFormElement | null>(null);
const editButton = ref<HTMLButtonElement | null>(null);
const localError = ref('');
const form = ref({ name: '', definition: '', status: '', owner_email: '', properties: '' });
const owner = computed(() => props.owners.find((user) => user.id === props.row.owner_id));
const ownerName = computed(() =>
  owner.value
    ? [owner.value.firstname, owner.value.lastname].filter(Boolean).join(' ') ||
      owner.value.username
    : null,
);
const labels: Record<string, string> = {
  name: 'Business term name',
  definition: 'Definition',
  status: 'Status',
  owner_email: 'Owner email',
  properties: 'Properties',
};
function text(value: unknown) {
  // Render all workbook values as inert text and retain structured property differences for review.
  return value == null || value === ''
    ? 'Not assigned'
    : typeof value === 'object'
      ? JSON.stringify(value, null, 2)
      : String(value);
}
function edit() {
  // Draft corrections are local until an explicit Save correction request revalidates the staged workbook.
  form.value = {
    name: props.row.values.name ?? '',
    definition: props.row.values.definition ?? '',
    status: props.row.values.status ?? '',
    owner_email: props.row.values.owner_email ?? '',
    properties: props.row.values.properties ?? '',
  };
  editing.value = true;
  void nextTick(() => editor.value?.querySelector('input')?.focus());
}
async function submitCorrection() {
  // Properties use the API's existing typed contract; malformed JSON is explained without losing entered text.
  localError.value = '';
  let properties: RowPatch['properties'];
  try {
    properties = form.value.properties.trim() ? JSON.parse(form.value.properties) : null;
  } catch {
    localError.value = 'Properties must be a valid JSON array of name/value objects.';
    return;
  }
  if (properties !== null && !Array.isArray(properties)) {
    localError.value = 'Properties must be a JSON array.';
    return;
  }
  if (await props.save(props.row.id, { ...form.value, properties })) {
    editing.value = false;
    await nextTick();
    editButton.value?.focus();
  }
}
</script>
<template>
  <section class="excel-row-detail" :aria-label="`Row ${row.row_number} details`">
    <p v-if="ownerName || row.values.owner_email" class="excel-row-detail__owner">
      <strong>Owner:</strong> {{ ownerName || 'Unresolved owner' }}
      <span v-if="row.values.owner_email">· {{ row.values.owner_email }}</span>
    </p>
    <ul v-if="row.issues.length" class="excel-row-detail__issues">
      <li
        v-for="(issue, index) in row.issues"
        :key="index"
        :class="{ 'excel-row-detail__warning': issue.severity === 'warning' }"
      >
        <strong
          >{{ issue.severity === 'warning' ? 'Warning' : 'Error'
          }}<template v-if="issue.field"> · {{ labels[issue.field] ?? issue.field }}</template
          >:</strong
        >
        {{ issue.message
        }}<span v-if="issue.field && row.values[issue.field]" class="excel-row-detail__value">{{
          row.values[issue.field]
        }}</span>
      </li>
    </ul>
    <div v-if="row.changes.length" class="excel-row-detail__changes">
      <div
        v-for="change in row.changes"
        :key="change.field"
        class="excel-row-detail__change"
        :class="{
          'excel-row-detail__publish': change.field === 'status' && change.after === 'published',
        }"
      >
        <strong
          >{{ labels[change.field] ?? change.field
          }}<span v-if="change.field === 'status' && change.after === 'published'">
            · Publication requested</span
          ></strong
        >
        <div>
          <small>Before</small
          ><BusinessTermStatusBadge
            v-if="
              change.field === 'status' &&
              (change.before === 'draft' || change.before === 'published')
            "
            :status="change.before"
          />
          <p v-else>{{ text(change.before) }}</p>
        </div>
        <div>
          <small>After</small
          ><BusinessTermStatusBadge
            v-if="
              change.field === 'status' &&
              (change.after === 'draft' || change.after === 'published')
            "
            :status="change.after"
          />
          <p v-else>{{ text(change.after) }}</p>
        </div>
      </div>
    </div>
    <dl v-else-if="row.outcome === 'new'" class="excel-row-detail__new">
      <template
        v-for="field in ['name', 'definition', 'status', 'owner_email', 'properties']"
        :key="field"
        ><dt>{{ labels[field] }}</dt>
        <dd>
          {{ row.values[field] || (field === 'status' ? 'Draft (default)' : 'Not assigned') }}
        </dd></template
      >
    </dl>
    <p v-else-if="!row.issues.length">No editable values changed.</p>
    <form v-if="editing" ref="editor" class="excel-row-form" @submit.prevent="submitCorrection">
      <label
        >Business term name<input
          v-model="form.name"
          class="glossary-form-control"
          maxlength="255"
          required
          :disabled="busy"
      /></label>
      <label
        >Definition<textarea
          v-model="form.definition"
          class="glossary-form-control"
          maxlength="32767"
          rows="3"
          :disabled="busy"
        />
      </label>
      <label
        >Status<select v-model="form.status" class="glossary-form-control" :disabled="busy">
          <option value="">Preserve existing / Draft for new</option>
          <option value="draft">Draft</option>
          <option value="published">Published</option>
        </select></label
      >
      <label
        >Owner email<input
          v-model="form.owner_email"
          class="glossary-form-control"
          maxlength="255"
          :disabled="busy"
        /><small
          >Blank preserves the existing owner. New terms require an existing user's email.</small
        ></label
      >
      <label
        >Properties JSON<textarea
          v-model="form.properties"
          class="glossary-form-control"
          rows="2"
          :disabled="busy"
        /><small>Blank preserves existing properties. Use [] to remove them.</small></label
      >
      <p v-if="localError" role="alert">{{ localError }}</p>
      <div class="excel-row-form__actions">
        <button type="button" class="tag-button" :disabled="busy" @click="editing = false">
          Cancel correction</button
        ><button
          type="submit"
          class="tag-button tag-button--primary"
          :disabled="busy || unavailable"
        >
          {{ busy ? 'Saving…' : 'Save correction' }}
        </button>
      </div>
    </form>
    <button
      v-else-if="!review"
      ref="editButton"
      type="button"
      class="tag-button"
      :disabled="busy || unavailable || row.outcome === 'conflict'"
      @click="edit"
    >
      Correct staged row
    </button>
    <p v-if="row.outcome === 'conflict'">
      Download a fresh export and upload a corrected workbook to review concurrent changes.
    </p>
  </section>
</template>
<style scoped>
.excel-row-detail {
  display: grid;
  gap: var(--space-3);
  font-size: var(--font-size-small);
}
.excel-row-detail p {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.excel-row-detail__owner {
  color: var(--fg-secondary);
}
.excel-row-detail__issues {
  margin: 0;
  padding-inline-start: var(--space-5);
  color: var(--status-danger);
}
.excel-row-detail__issues .excel-row-detail__warning {
  color: var(--status-warning);
}
.excel-row-detail__value {
  display: block;
  white-space: pre-wrap;
  font-size: var(--font-size-caption);
}
.excel-row-detail__changes {
  display: grid;
  gap: var(--space-3);
}
.excel-row-detail__change {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2) var(--space-4);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.excel-row-detail__change > strong {
  grid-column: 1 / -1;
}
.excel-row-detail__change small {
  display: block;
  margin-bottom: var(--space-1);
  color: var(--fg-secondary);
}
.excel-row-detail__publish {
  border-color: var(--status-warning);
}
.excel-row-detail__new {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--space-2) var(--space-4);
  margin: 0;
}
.excel-row-detail__new dd {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.excel-row-form {
  display: grid;
  gap: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.excel-row-form label {
  display: grid;
  gap: var(--space-1);
}
.excel-row-form small {
  color: var(--fg-secondary);
}
.excel-row-form textarea {
  padding: var(--space-3);
  resize: vertical;
}
.excel-row-form__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
@media (max-width: 640px) {
  .excel-row-detail__change {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
