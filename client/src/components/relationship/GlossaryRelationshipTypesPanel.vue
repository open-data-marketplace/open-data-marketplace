<script setup lang="ts">
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import '../shared/editor-form.css';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import { computed, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import { ApiError } from '../../services/auth';
import type { Glossary } from '../../services/glossaries';
import { getEffectiveCapabilities } from '../../services/authorization';
import {
  addStarterRelationshipTypes,
  createRelationshipType,
  getStarterRelationshipTypes,
  listRelationshipTypes,
  setRelationshipTypeRetired,
  updateRelationshipType,
  type RelationshipType,
} from '../../services/relationships';
import type { RelationshipTypeCreate } from '../../services/generated/relationship_type_create';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';

const KEY_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;
const MAX_TEXT = 255;
const PAGE_SIZE = 10;

type StateFilter = 'active' | 'retired' | 'all';
type FieldName = 'key' | 'label' | 'description' | 'inverse_label';

const props = defineProps<{ glossary: Glossary; currentUser?: User }>();

const types = ref<RelationshipType[]>([]);
const loading = ref(true);
const loadError = ref('');
const actionError = ref('');
const notice = ref('');
const busy = ref(false);
const stale = ref(false);
const editing = ref<RelationshipType | null>(null);
const formOpen = ref(false);
const stateFilter = ref<StateFilter>('active');
const search = ref('');
const page = ref(1);
const fieldErrors = ref<Partial<Record<FieldName, string>>>({});
const starterDialog = ref<HTMLDialogElement | null>(null);
const starterTypes = ref<RelationshipTypeCreate[]>([]);
const starterLoading = ref(false);
const starterBusy = ref(false);
const starterError = ref('');

const key = ref('');
const label = ref('');
const description = ref('');
const inverseLabel = ref('');
const hierarchical = ref(false);
const acyclic = ref(false);
const allowSelf = ref(false);

const stateOptions = [
  { value: 'active', label: 'Active' },
  { value: 'retired', label: 'Retired' },
  { value: 'all', label: 'All' },
];

const canManage = ref(false);
const filtered = computed(() => {
  const term = search.value.trim().toLowerCase();
  return types.value.filter(
    (type) =>
      (stateFilter.value === 'all' || type.state === stateFilter.value) &&
      (!term || type.label.toLowerCase().includes(term) || type.key.toLowerCase().includes(term)),
  );
});
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE_SIZE)));
const visible = computed(() =>
  filtered.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
);

function clearFilters() {
  search.value = '';
  stateFilter.value = 'all';
}

watch([stateFilter, search], () => {
  page.value = 1;
});

async function load() {
  loading.value = true;
  loadError.value = '';
  try {
    types.value = await listRelationshipTypes(props.glossary.id, true);
    page.value = Math.min(page.value, pageCount.value);
    try {
      const capabilities = await getEffectiveCapabilities('glossary', {
        resourceId: props.glossary.id,
      });
      canManage.value = capabilities.manage_relationships === true;
    } catch {
      canManage.value = false;
      actionError.value = 'Governance permissions could not be verified.';
    }
  } catch {
    loadError.value = 'Relationship types could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}

async function openStarterDialog() {
  starterError.value = '';
  actionError.value = '';
  notice.value = '';
  starterTypes.value = [];
  const dialog = starterDialog.value;
  if (dialog && typeof dialog.showModal === 'function') dialog.showModal();
  else dialog?.setAttribute('open', '');
  starterLoading.value = true;
  const glossaryId = props.glossary.id;
  try {
    const definitions = await getStarterRelationshipTypes(glossaryId);
    if (glossaryId === props.glossary.id) starterTypes.value = definitions;
  } catch (caught) {
    starterError.value = `${caught instanceof Error ? caught.message : 'Starter relationships could not be loaded.'} Retry loading or contact your glossary administrator.`;
  } finally {
    starterLoading.value = false;
  }
}

function closeStarterDialog() {
  if (starterBusy.value) return;
  const dialog = starterDialog.value;
  if (dialog && typeof dialog.close === 'function') dialog.close();
  else dialog?.removeAttribute('open');
}

function starterKeyStatus(key: string) {
  const existing = types.value.find((type) => type.key === key);
  if (existing) return `Already exists (${existing.state}); will remain unchanged.`;
  return loading.value || loadError.value
    ? 'Existing keys could not be checked. The server will skip any existing key.'
    : 'Missing; will be added.';
}

async function installStarterTypes() {
  if (starterBusy.value || starterLoading.value || !starterTypes.value.length) return;
  starterBusy.value = true;
  starterError.value = '';
  const glossaryId = props.glossary.id;
  try {
    const result = await addStarterRelationshipTypes(glossaryId);
    if (glossaryId !== props.glossary.id) return;
    notice.value =
      result.created_count === 0
        ? 'All starter relationship keys already exist. No types were added.'
        : `Added ${result.created_count} starter relationship ${result.created_count === 1 ? 'type' : 'types'}. ${result.skipped_count} already existed.`;
    if (result.results.some((item) => item.outcome === 'existing_retired')) {
      notice.value += ' Some starter keys belong to retired types and were not reactivated.';
    }
    closeStarterDialog();
    await load();
  } catch (caught) {
    starterError.value = `${caught instanceof Error ? caught.message : 'Starter relationships could not be added.'} Please retry. If the problem persists, contact your glossary administrator.`;
  } finally {
    starterBusy.value = false;
  }
}

function openForm(type: RelationshipType | null) {
  editing.value = type;
  key.value = type?.key ?? '';
  label.value = type?.label ?? '';
  description.value = type?.description ?? '';
  inverseLabel.value = type?.inverse_label ?? '';
  hierarchical.value = type?.hierarchical ?? false;
  acyclic.value = type?.acyclic ?? false;
  allowSelf.value = type?.allow_self ?? false;
  fieldErrors.value = {};
  actionError.value = '';
  stale.value = false;
  formOpen.value = true;
}

function closeForm() {
  formOpen.value = false;
  editing.value = null;
  stale.value = false;
}

function validate() {
  const errors: Partial<Record<FieldName, string>> = {};
  const keyValue = key.value.trim();
  if (!editing.value && !KEY_PATTERN.test(keyValue)) {
    errors.key =
      'Use lowercase letters, digits and underscores, starting with a letter (max 64 characters).';
  }
  if (!label.value.trim()) errors.label = 'Enter a label.';
  else if (label.value.trim().length > MAX_TEXT)
    errors.label = `Use at most ${MAX_TEXT} characters.`;
  if (!description.value.trim()) errors.description = 'Enter a description.';
  if (inverseLabel.value.trim().length > MAX_TEXT)
    errors.inverse_label = `Use at most ${MAX_TEXT} characters.`;
  fieldErrors.value = errors;
  return Object.keys(errors).length === 0;
}

async function save() {
  if (busy.value || !validate()) return;
  busy.value = true;
  actionError.value = '';
  stale.value = false;
  const data = {
    label: label.value.trim(),
    description: description.value.trim(),
    inverse_label: inverseLabel.value.trim() || null,
    hierarchical: hierarchical.value,
    acyclic: acyclic.value || hierarchical.value,
    allow_self: allowSelf.value,
  };
  try {
    if (editing.value) {
      await updateRelationshipType(editing.value, data);
      notice.value = 'Relationship type updated.';
    } else {
      await createRelationshipType(props.glossary.id, { ...data, key: key.value.trim() });
      notice.value = 'Relationship type created.';
    }
    closeForm();
    await load();
  } catch (caught) {
    const status = caught instanceof ApiError ? caught.status : 0;
    const message =
      caught instanceof Error ? caught.message : 'The relationship type could not be saved.';
    if (status === 409 && !editing.value) fieldErrors.value = { key: message };
    else actionError.value = message;
    stale.value = status === 412;
    if (stale.value) actionError.value = 'This relationship type was changed by someone else.';
  } finally {
    busy.value = false;
  }
}

async function reloadEditing() {
  const id = editing.value?.id;
  await load();
  const latest = types.value.find((type) => type.id === id);
  if (latest) openForm(latest);
  else closeForm();
}

async function toggleRetired(type: RelationshipType) {
  if (busy.value) return;
  const retiring = type.state === 'active';
  if (
    retiring &&
    !(await confirmAction(
      `Retire "${type.label}"? Existing relationships stay, but no new ones can use it.`,
      'Retire relationship type',
    ))
  )
    return;
  busy.value = true;
  actionError.value = '';
  try {
    await setRelationshipTypeRetired(type, retiring);
    notice.value = retiring ? 'Relationship type retired.' : 'Relationship type restored.';
    await load();
  } catch (caught) {
    actionError.value =
      caught instanceof ApiError && caught.status === 412
        ? 'This relationship type was changed by someone else. Reload to see the latest version.'
        : caught instanceof Error
          ? caught.message
          : 'The relationship type could not be updated.';
    if (caught instanceof ApiError && caught.status === 412) await load();
  } finally {
    busy.value = false;
  }
}

watch(
  () => props.glossary.id,
  () => {
    closeForm();
    starterDialog.value?.close();
    void load();
  },
  { immediate: true },
);
</script>

<template>
  <section
    id="glossary-relationships-panel"
    class="relationship-types-panel"
    role="tabpanel"
    tabindex="0"
    aria-labelledby="glossary-relationships-tab"
  >
    <div class="relationship-types-header">
      <div>
        <h2>Relationship types</h2>
        <p>
          Define which relationships Business Terms in this glossary can use, such as "owns" or "is
          a type of".
        </p>
        <a class="relationship-types-link" :href="`#glossary/${glossary.id}/relationships`">
          <MarketplaceIcon name="network" />
          View relationship overview
        </a>
      </div>
      <div v-if="canManage && !formOpen" class="relationship-type-actions">
        <button
          class="secondary-button"
          type="button"
          :disabled="busy || starterBusy"
          @click="openStarterDialog"
        >
          Add starter relationships
        </button>
        <MarketplacePrimaryAction label="Add relationship type" @click="openForm(null)" />
      </div>
    </div>

    <dialog
      v-if="canManage"
      ref="starterDialog"
      class="starter-relationships-dialog"
      aria-labelledby="starter-relationships-title"
      aria-describedby="starter-relationships-help"
      :aria-busy="starterBusy || starterLoading"
      @cancel.prevent="closeStarterDialog"
    >
      <h2 id="starter-relationships-title">Add starter relationships</h2>
      <p id="starter-relationships-help">
        Adds missing starter relationship types to this glossary. Existing types will remain
        unchanged.
      </p>
      <p>
        These settings are starter defaults, not universal rules for these labels. No relationships
        between terms or automatic reverse assertions are created.
      </p>
      <p v-if="starterLoading" role="status">Loading starter relationships...</p>
      <ul class="starter-relationships-list">
        <li v-for="type in starterTypes" :key="type.key">
          <h3>
            {{ type.label }} <code>{{ type.key }}</code>
          </h3>
          <p>{{ type.description }}</p>
          <p>Inverse label: {{ type.inverse_label }}</p>
          <p>
            Hierarchical: {{ type.hierarchical ? 'Yes' : 'No' }}. Acyclic:
            {{ type.acyclic ? 'Yes' : 'No' }}. Allow self: {{ type.allow_self ? 'Yes' : 'No' }}.
          </p>
          <p>{{ starterKeyStatus(type.key) }}</p>
        </li>
      </ul>
      <p v-if="starterError" class="glossary-edit-error" role="alert">
        {{ starterError }}
      </p>
      <div class="glossary-form-actions">
        <button
          class="secondary-button"
          type="button"
          :disabled="starterBusy"
          autofocus
          @click="closeStarterDialog"
        >
          Cancel
        </button>
        <button
          v-if="!starterLoading && !starterTypes.length"
          class="secondary-button"
          type="button"
          @click="openStarterDialog"
        >
          Retry loading
        </button>
        <button
          class="save-button"
          type="button"
          :disabled="starterBusy || starterLoading || !starterTypes.length"
          @click="installStarterTypes"
        >
          {{ starterBusy ? 'Adding starter relationships...' : 'Add starter relationships' }}
        </button>
      </div>
      <p v-if="starterBusy" role="status">Adding starter relationships...</p>
    </dialog>

    <p v-if="notice" class="glossary-form-message" role="status">
      {{ notice }}
    </p>
    <p v-if="actionError && !formOpen" class="glossary-edit-error" role="alert">
      {{ actionError }}
    </p>

    <form
      v-if="formOpen"
      class="relationship-type-form"
      :aria-label="editing ? 'Edit relationship type' : 'Add relationship type'"
      novalidate
      @submit.prevent="save"
    >
      <div class="glossary-form-grid">
        <div class="glossary-form-field">
          <label for="relationship-type-key">Key <span aria-hidden="true">*</span></label>
          <input
            id="relationship-type-key"
            v-model="key"
            class="glossary-form-control"
            :readonly="!!editing"
            :aria-invalid="!!fieldErrors.key"
            aria-describedby="relationship-type-key-help relationship-type-key-error"
            maxlength="64"
            autocomplete="off"
          />
          <p id="relationship-type-key-help" class="glossary-form-message">
            {{
              editing
                ? 'The key cannot be changed.'
                : 'Stable identifier within this glossary, for example "owns".'
            }}
          </p>
          <p
            v-if="fieldErrors.key"
            id="relationship-type-key-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ fieldErrors.key }}
          </p>
        </div>
        <div class="glossary-form-field">
          <label for="relationship-type-label">Label <span aria-hidden="true">*</span></label>
          <input
            id="relationship-type-label"
            v-model="label"
            class="glossary-form-control"
            :aria-invalid="!!fieldErrors.label"
            aria-describedby="relationship-type-label-help relationship-type-label-error"
            :maxlength="MAX_TEXT"
          />
          <p id="relationship-type-label-help" class="glossary-form-message">
            The relationship name shown to readers.
          </p>
          <p
            v-if="fieldErrors.label"
            id="relationship-type-label-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ fieldErrors.label }}
          </p>
        </div>
        <div class="glossary-form-field">
          <label for="relationship-type-inverse">Inverse label</label>
          <input
            id="relationship-type-inverse"
            v-model="inverseLabel"
            class="glossary-form-control"
            :aria-invalid="!!fieldErrors.inverse_label"
            aria-describedby="relationship-type-inverse-help relationship-type-inverse-error"
            :maxlength="MAX_TEXT"
          />
          <p id="relationship-type-inverse-help" class="glossary-form-message">
            Wording when viewed from the target term, for example "owned by".
          </p>
          <p
            v-if="fieldErrors.inverse_label"
            id="relationship-type-inverse-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ fieldErrors.inverse_label }}
          </p>
        </div>
        <div class="glossary-form-field">
          <label for="relationship-type-description"
            >Description <span aria-hidden="true">*</span></label
          >
          <textarea
            id="relationship-type-description"
            v-model="description"
            class="glossary-form-control glossary-form-control--textarea"
            :aria-invalid="!!fieldErrors.description"
            aria-describedby="relationship-type-description-error"
          />
          <p
            v-if="fieldErrors.description"
            id="relationship-type-description-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ fieldErrors.description }}
          </p>
        </div>
        <fieldset class="relationship-type-form__flags glossary-form-field--full">
          <legend>Rules</legend>
          <label>
            <input v-model="hierarchical" type="checkbox" /> Hierarchical
            <small
              >Identifies a hierarchical semantic relationship; hierarchical types are also kept
              acyclic.</small
            >
          </label>
          <label>
            <input v-model="acyclic" type="checkbox" :disabled="hierarchical" /> Acyclic
            <small>Prevents circular paths for this relationship type.</small>
          </label>
          <label>
            <input v-model="allowSelf" type="checkbox" :disabled="hierarchical || acyclic" /> Allow
            self
            <small>Permits a term to relate to itself (not possible for acyclic types).</small>
          </label>
          <small v-if="editing">Rules cannot change once relationships use this type.</small>
        </fieldset>
      </div>
      <div v-if="actionError" class="glossary-edit-error" role="alert">
        {{ actionError }}
        <button v-if="stale" class="secondary-button" type="button" @click="reloadEditing">
          Reload latest
        </button>
      </div>
      <div class="glossary-form-actions">
        <button class="secondary-button" type="button" :disabled="busy" @click="closeForm">
          Cancel
        </button>
        <button class="save-button" type="submit" :disabled="busy">
          {{ busy ? 'Saving…' : 'Save relationship type' }}
        </button>
      </div>
    </form>

    <div class="relationship-type-filters">
      <MarketplaceSearchField
        id="relationship-type-search"
        v-model="search"
        label="Search relationship types by label or key"
        placeholder="Search relationship types..."
        compact
      />
      <AppSelect
        id="relationship-type-state"
        v-model="stateFilter"
        label="State"
        :options="stateOptions"
        size="compact"
      />
    </div>

    <div class="relationship-types-results" :aria-busy="loading">
      <MarketplaceLoadingRows
        v-if="loading"
        label="Loading relationship types..."
        :rows="4"
        compact
      />
      <div v-else-if="loadError" class="relationship-types-state relationship-types-state--error">
        <span class="relationship-types-state__icon" aria-hidden="true">!</span>
        <h3>Relationship types couldn't be loaded</h3>
        <p role="alert">
          {{ loadError }}
        </p>
        <button class="secondary-button" type="button" @click="load">Retry</button>
      </div>
      <div v-else-if="!types.length" class="relationship-types-state">
        <span class="relationship-types-state__icon">
          <MarketplaceIcon name="network" />
        </span>
        <h3>No relationship types yet</h3>
        <p>No relationship types have been defined for this glossary.</p>
        <MarketplacePrimaryAction
          v-if="canManage && !formOpen"
          label="Add relationship type"
          @click="openForm(null)"
        />
      </div>
      <div v-else-if="!filtered.length" class="relationship-types-state">
        <span class="relationship-types-state__icon">
          <MarketplaceIcon name="search" />
        </span>
        <h3>No matching relationship types</h3>
        <p>
          No relationship types match the current filters. Try another search term or change the
          State filter.
        </p>
        <button class="secondary-button" type="button" @click="clearFilters">Clear filters</button>
      </div>
      <template v-else>
        <div class="relationship-types-results__head">
          <h3>Relationship types</h3>
          <span>{{ filtered.length }}</span>
        </div>
        <MarketplaceTableSurface
          class="relationship-types-table"
          label="Relationship types table"
          compact
        >
          <!-- Descriptive relationship labels receive space released by bounded status/action columns. -->
          <caption class="sr-only">
            Relationship types of
            {{
              glossary.name
            }}
          </caption>
          <colgroup>
            <col class="relationship-types-table__identity" />
            <col class="relationship-types-table__key" />
            <col class="relationship-types-table__inverse" />
            <col />
            <col class="relationship-types-table__state" />
            <col v-if="canManage" class="relationship-types-table__actions" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Relationship</th>
              <th scope="col">Key</th>
              <th scope="col">Inverse label</th>
              <th scope="col">Rules</th>
              <th scope="col">State</th>
              <th v-if="canManage" scope="col">
                <span class="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="type in visible" :key="type.id">
              <td>
                <div class="relationship-type-name">
                  <span class="relationship-type-name__badge" aria-hidden="true">
                    <MarketplaceIcon name="network" />
                  </span>
                  <div class="relationship-type-name__copy">
                    <strong>{{ type.label }}</strong>
                    <div v-if="type.description" class="relationship-type-description">
                      <DescriptionPreview :text="type.description" />
                    </div>
                  </div>
                </div>
              </td>
              <td>
                <code>{{ type.key }}</code>
              </td>
              <td>{{ type.inverse_label ?? '—' }}</td>
              <td>
                <span
                  v-if="type.hierarchical || type.acyclic || type.allow_self"
                  class="relationship-type-rules"
                >
                  <span v-if="type.hierarchical">Hierarchical</span>
                  <span v-if="type.acyclic">Acyclic</span>
                  <span v-if="type.allow_self">Allow self</span>
                </span>
                <span v-else>—</span>
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="type.state === 'active' ? 'Active' : 'Retired'"
                  :tone="type.state === 'active' ? 'success' : 'neutral'"
                  with-indicator
                />
              </td>
              <td v-if="canManage">
                <div class="relationship-type-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit relationship type ${type.label}`"
                    :disabled="busy"
                    @click="openForm(type)"
                  />
                  <MarketplaceIconAction
                    v-if="type.state === 'active'"
                    name="trash"
                    danger
                    :label="`Retire relationship type ${type.label}`"
                    :disabled="busy"
                    @click="toggleRetired(type)"
                  />
                  <MarketplaceIconAction
                    v-else
                    name="check"
                    :label="`Restore relationship type ${type.label}`"
                    :disabled="busy"
                    @click="toggleRetired(type)"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <nav
          v-if="pageCount > 1"
          class="relationship-type-pagination"
          aria-label="Relationship types pagination"
        >
          <button class="secondary-button" type="button" :disabled="page <= 1" @click="page -= 1">
            Previous
          </button>
          <span>Page {{ page }} of {{ pageCount }}</span>
          <button
            class="secondary-button"
            type="button"
            :disabled="page >= pageCount"
            @click="page += 1"
          >
            Next
          </button>
        </nav>
      </template>
    </div>
  </section>
</template>

<style scoped>
.starter-relationships-dialog {
  max-height: calc(100dvh - var(--space-8));
  overflow-y: auto;
}
.starter-relationships-list {
  display: grid;
  gap: var(--space-4);
  padding: 0;
  list-style: none;
}
.starter-relationships-list li {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.starter-relationships-list h3 {
  margin: 0;
  font-size: var(--font-size-body);
}
.starter-relationships-list p {
  margin-block: var(--space-2);
  font-size: var(--font-size-small);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.relationship-type-form {
  margin-block: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.relationship-type-form__flags {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  border: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.relationship-type-form__flags legend {
  padding: 0;
  font-weight: var(--font-weight-semibold);
}
.relationship-type-form__flags small {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.relationship-type-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: var(--space-4);
  margin-block: var(--space-4);
}
.relationship-type-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.relationship-type-pagination {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-4);
  font-size: var(--font-size-small);
}
</style>

<style scoped>
.relationship-types-panel {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
  padding-top: var(--space-5);
}
.relationship-types-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
}
.relationship-types-header h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-card-title);
}
.relationship-types-header p {
  max-width: 44rem;
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.relationship-types-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
  color: var(--action-bg);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.relationship-types-link .icon {
  width: 16px;
  height: 16px;
}
.relationship-type-filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 200px;
  align-items: end;
  gap: var(--space-3);
  margin-top: var(--space-2);
}
.relationship-types-results {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.relationship-types-results :deep(.marketplace-table-scroll) {
  border: 0;
  border-radius: 0;
}
.relationship-types-results__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.relationship-types-results__head h3 {
  margin: 0;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  color: var(--fg-primary);
}
.relationship-types-results__head span {
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill, 999px);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.relationship-types-state {
  display: grid;
  justify-items: center;
  gap: var(--space-2);
  padding: var(--space-6) var(--space-4);
  text-align: center;
}
.relationship-types-state h3 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-body);
}
.relationship-types-state p {
  max-width: 30rem;
  margin: 0 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.relationship-types-state__icon {
  display: inline-flex;
  width: 40px;
  height: 40px;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--action-bg);
  font-weight: 700;
}
.relationship-types-state--error .relationship-types-state__icon {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}

.relationship-types-table__identity {
  width: 32%;
}
.relationship-types-table__key {
  width: 20%;
}
.relationship-types-table__inverse {
  width: 18%;
}
.relationship-types-table__state {
  width: var(--table-state-width);
}
.relationship-types-table__actions {
  width: var(--table-actions-pair-width);
}
.relationship-types-table :deep(table) {
  /* Local scrolling is preferable to crushing rule labels or shrinking the existing action targets. */
  min-width: 64rem;
}
.relationship-type-name__copy {
  min-width: 0;
}
.relationship-type-name {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.relationship-type-name__badge {
  display: inline-flex;
  flex: none;
  width: 36px;
  height: 36px;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--action-bg);
}
.relationship-type-name strong {
  display: block;
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
}
.relationship-type-description {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.relationship-type-rules {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.relationship-type-rules span {
  padding: 0 var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill, 999px);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.relationship-type-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
}
.relationship-type-pagination {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.relationship-type-form {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.relationship-type-form__flags {
  display: grid;
  gap: var(--space-2);
  border: 0;
  padding: 0;
}
.relationship-type-form__flags small {
  display: block;
  color: var(--fg-secondary);
}

@media (max-width: 720px) {
  .relationship-types-header {
    flex-direction: column;
    align-items: stretch;
  }
  .relationship-type-filters {
    grid-template-columns: 1fr;
  }
}
</style>
