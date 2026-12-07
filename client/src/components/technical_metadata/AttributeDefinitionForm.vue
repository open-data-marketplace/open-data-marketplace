<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { computed, ref, watch } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AssetType } from '../../services/assetTypes';
import {
  createAttributeDefinition,
  updateAttributeDefinition,
  attributeDataTypeLabel,
  type AttributeDefinition,
  type AttributeDataType,
} from '../../services/assetAttributeTypes';
import { formatAttributeDefault, parseAttributeDefault } from '../../services/attributeDefaults';
import type { JsonValue } from '../../services/generated/json_value';

const props = defineProps<{
  definition: AttributeDefinition | null;
  assetTypes: AssetType[];
  dataTypes: AttributeDataType[];
}>();
const emit = defineEmits<{ saved: []; cancel: [] }>();
const form = ref({
  name: props.definition?.name ?? '',
  code: props.definition?.code ?? '',
  description: props.definition?.description ?? '',
  asset_type_id: props.definition?.asset_type_id ?? null,
  data_type: props.definition?.data_type ?? null,
  is_required: props.definition?.is_required ?? false,
  is_multi_value: props.definition?.is_multi_value ?? false,
  is_active: props.definition?.is_active ?? true,
  sort_order: props.definition?.sort_order ?? 0,
});
const useDefault = ref(props.definition?.default_value != null);
const defaultText = ref(
  props.definition
    ? formatAttributeDefault(
        props.definition.default_value,
        props.definition.data_type,
        props.definition.is_multi_value,
      )
    : '',
);
const saving = ref(false);
const error = ref('');
const defaultError = ref('');
watch(
  [defaultText, useDefault, () => form.value.data_type, () => form.value.is_multi_value],
  () => {
    defaultError.value = '';
  },
);
const assetTypeOptions = computed(() =>
  props.assetTypes.map((type) => ({
    value: type.id,
    label: `${type.name}${type.is_active ? '' : ' (Inactive)'}`,
  })),
);
const dataTypeOptions = computed(() =>
  props.dataTypes.map((value) => ({ value, label: attributeDataTypeLabel(value) })),
);
const booleanOptions = [
  { value: 'true', label: 'true' },
  { value: 'false', label: 'false' },
];
const jsonEditor = computed(() => form.value.is_multi_value || form.value.data_type === 'json');
const defaultHelp = computed(() => {
  if (form.value.is_multi_value)
    return 'Enter a JSON array of values matching the selected data type. Decimal values may be strings to preserve precision.';
  if (form.value.data_type === 'json') return 'Enter valid JSON. JSON null means no default.';
  if (form.value.data_type === 'datetime')
    return 'Use ISO 8601, for example 2026-01-31T14:30:00Z. An offset is converted to UTC; without an offset, the time is UTC.';
  if (form.value.data_type === 'decimal')
    return 'Enter a decimal number. It is sent as text to preserve precision.';
  return 'Applied only when a new Asset of this type is created. Existing Asset values are not changed.';
});

async function save() {
  if (saving.value) return;
  error.value = '';
  defaultError.value = '';
  if (form.value.asset_type_id === null || form.value.data_type === null) {
    error.value = 'Select an Asset Type and a data type.';
    return;
  }
  let defaultValue: JsonValue = null;
  if (useDefault.value) {
    try {
      defaultValue = parseAttributeDefault(
        defaultText.value,
        form.value.data_type,
        form.value.is_multi_value,
      );
    } catch (caught) {
      defaultError.value = caught instanceof Error ? caught.message : 'Default value is invalid.';
      return;
    }
  }
  if (
    props.definition?.is_active &&
    !form.value.is_active &&
    !(await confirmAction(
      `Deactivate ${props.definition.name} for ${props.definition.asset_type.name}? Stored Asset values are kept.`,
      'Deactivate attribute',
    ))
  )
    return;
  saving.value = true;
  const payload = {
    name: form.value.name.trim(),
    description: form.value.description.trim() || null,
    data_type: form.value.data_type,
    is_required: form.value.is_required,
    is_multi_value: form.value.is_multi_value,
    default_value: defaultValue,
    is_active: form.value.is_active,
    sort_order: form.value.sort_order,
  };
  try {
    if (props.definition) await updateAttributeDefinition(props.definition.id, payload);
    else
      await createAttributeDefinition(form.value.asset_type_id, {
        ...payload,
        code: form.value.code.trim(),
      });
    emit('saved');
  } catch (caught) {
    error.value =
      caught instanceof Error
        ? caught.message
        : 'Attribute definition could not be saved. Try again.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <form class="attribute-definition-form" :aria-busy="saving" @submit.prevent="save">
    <div class="glossary-form-grid">
      <div class="glossary-form-field">
        <label for="attribute-name">Name <span aria-hidden="true">*</span></label>
        <input
          id="attribute-name"
          v-model="form.name"
          class="glossary-form-control"
          maxlength="255"
          pattern=".*\S.*"
          required
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field">
        <label for="attribute-code">Code <span aria-hidden="true">*</span></label>
        <input
          id="attribute-code"
          v-model="form.code"
          class="glossary-form-control"
          maxlength="100"
          pattern="[a-z][a-z0-9_]*"
          title="Lowercase letters, digits and underscores, starting with a letter"
          :disabled="saving || !!definition"
          :required="!definition"
        />
        <p class="glossary-form-message">
          {{
            definition
              ? 'Stable identifier; it cannot be changed after creation.'
              : 'Use lowercase letters, digits and underscores. The code must be unique within the selected Asset Type.'
          }}
        </p>
      </div>
      <div class="glossary-form-field glossary-form-field--full">
        <label for="attribute-description">Description</label>
        <textarea
          id="attribute-description"
          v-model="form.description"
          class="glossary-form-control glossary-form-control--textarea"
          rows="3"
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field">
        <AppSelect
          id="attribute-data-type"
          v-model="form.data_type"
          label="Data type"
          :options="dataTypeOptions"
          placeholder="Select data type"
          required
          :disabled="saving || !!definition?.has_values"
          :helper-text="
            definition?.has_values ? 'Data type cannot change while stored Asset values exist.' : ''
          "
        />
      </div>
      <div class="glossary-form-field">
        <label for="attribute-sort-order">Sort order</label>
        <input
          id="attribute-sort-order"
          v-model.number="form.sort_order"
          type="number"
          step="1"
          required
          class="glossary-form-control"
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field attribute-definition-form__checkbox">
        <input
          id="attribute-required"
          v-model="form.is_required"
          type="checkbox"
          :disabled="saving"
        />
        <label for="attribute-required">Required for this Asset Type</label>
      </div>
      <div class="glossary-form-field attribute-definition-form__checkbox">
        <input
          id="attribute-multi-value"
          v-model="form.is_multi_value"
          type="checkbox"
          :disabled="saving || !!definition?.has_values"
        />
        <label for="attribute-multi-value">Multiple values</label>
        <p v-if="definition?.has_values" class="glossary-form-message">
          Multiple values cannot change while stored Asset values exist.
        </p>
      </div>
      <div class="glossary-form-field attribute-definition-form__checkbox">
        <input id="attribute-active" v-model="form.is_active" type="checkbox" :disabled="saving" />
        <label for="attribute-active">Active</label>
      </div>
    </div>
    <section
      class="attribute-definition-form__section"
      aria-labelledby="attribute-applicability-title"
    >
      <h4 id="attribute-applicability-title">Applicable Asset Type</h4>
      <p>Define which technical Asset Type may use this metadata attribute.</p>
      <AppSelect
        id="attribute-asset-type"
        v-model="form.asset_type_id"
        label="Asset Type"
        :options="assetTypeOptions"
        placeholder="Select asset type"
        searchable
        required
        :disabled="saving || !!definition"
        helper-text="Each definition belongs to one Asset Type. To use the same code for another Asset Type, create a separate definition. The assignment cannot change after creation."
      />
    </section>
    <section class="attribute-definition-form__section" aria-labelledby="attribute-default-title">
      <h4 id="attribute-default-title">Default value</h4>
      <p>This is an optional creation default, not an individual Asset's current value.</p>
      <div class="attribute-definition-form__default-toggle">
        <input id="attribute-use-default" v-model="useDefault" type="checkbox" :disabled="saving" />
        <label for="attribute-use-default">Use a default value</label>
      </div>
      <div v-if="useDefault" class="glossary-form-field">
        <template v-if="!jsonEditor && form.data_type === 'boolean'">
          <AppSelect
            id="attribute-default"
            v-model="defaultText"
            label="Default value"
            :options="booleanOptions"
            placeholder="Select true or false"
            :disabled="saving"
            :error="defaultError"
            :helper-text="defaultHelp"
          />
        </template>
        <template v-else>
          <label for="attribute-default">Default value</label>
          <textarea
            v-if="jsonEditor || form.data_type === 'text'"
            id="attribute-default"
            v-model="defaultText"
            class="glossary-form-control glossary-form-control--textarea"
            rows="3"
            :disabled="saving"
            :aria-invalid="!!defaultError"
            :aria-describedby="`attribute-default-help${defaultError ? ' attribute-default-error' : ''}`"
          />
          <input
            v-else
            id="attribute-default"
            v-model="defaultText"
            class="glossary-form-control"
            :type="form.data_type === 'date' ? 'date' : 'text'"
            :inputmode="
              form.data_type === 'integer'
                ? 'numeric'
                : form.data_type === 'decimal'
                  ? 'decimal'
                  : 'text'
            "
            :disabled="saving"
            :aria-invalid="!!defaultError"
            :aria-describedby="`attribute-default-help${defaultError ? ' attribute-default-error' : ''}`"
          />
          <p id="attribute-default-help" class="glossary-form-message">
            {{ defaultHelp }}
          </p>
          <p
            v-if="defaultError"
            id="attribute-default-error"
            class="glossary-edit-error"
            role="alert"
          >
            {{ defaultError }}
          </p>
        </template>
      </div>
      <p v-else class="glossary-form-message">No default value will be applied to new Assets.</p>
    </section>
    <p v-if="error" class="glossary-edit-error" role="alert">
      {{ error }}
    </p>
    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button class="save-button" type="submit" :disabled="saving">
        {{ saving ? 'Saving...' : definition ? 'Save changes' : 'Create attribute' }}
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.attribute-definition-form {
  padding: var(--space-5);
}
.attribute-definition-form__checkbox {
  grid-template-columns: auto 1fr;
  align-items: center;
  justify-content: start;
}
.attribute-definition-form__checkbox label {
  margin: 0;
}
.attribute-definition-form__checkbox p {
  grid-column: 1 / -1;
  margin: 0;
}
.attribute-definition-form__section {
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
}
.attribute-definition-form__section h4 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
}
.attribute-definition-form__section > p {
  margin: var(--space-2) 0 var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.attribute-definition-form__default-toggle {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
@media (max-width: 700px) {
  .attribute-definition-form {
    padding: var(--space-4);
  }
}
</style>
