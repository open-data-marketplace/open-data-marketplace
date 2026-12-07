<script setup lang="ts">
import AppSelect from '../shared/AppSelect.vue';
import type { ConnectorOptionField } from '../../services/generated/connector_option_field';

import type { OptionValues } from './connectorOptions';
const props = defineProps<{ fields: ConnectorOptionField[]; modelValue: OptionValues }>();
const emit = defineEmits<{ 'update:modelValue': [OptionValues] }>();
function update(field: ConnectorOptionField, event: Event) {
  // Each adapter declares its fields; this renderer never infers behavior from a database type name.
  const input = event.target as HTMLInputElement;
  const value =
    field.kind === 'checkbox'
      ? input.checked
      : field.kind === 'number'
        ? input.valueAsNumber
        : input.value;
  emit('update:modelValue', { ...props.modelValue, [field.key]: value });
}
</script>
<template>
  <div class="glossary-form-grid">
    <div
      v-for="field in fields"
      :key="field.key"
      class="glossary-form-field"
      :class="{ 'glossary-form-field--full': ['schemas', 'names'].includes(field.kind) }"
    >
      <label
        v-if="!['checkbox', 'select'].includes(field.kind)"
        :for="`source-option-${field.key}`"
      >
        {{ field.label }}
      </label>
      <textarea
        v-if="['schemas', 'names'].includes(field.kind)"
        :id="`source-option-${field.key}`"
        class="glossary-form-control"
        rows="3"
        :value="String(modelValue[field.key] ?? '')"
        :aria-describedby="`source-option-${field.key}-help`"
        @input="update(field, $event)"
      />
      <label v-else-if="field.kind === 'checkbox'" class="connector-checkbox">
        <input
          :id="`source-option-${field.key}`"
          type="checkbox"
          :checked="!!modelValue[field.key]"
          @change="update(field, $event)"
        />
        {{ field.label }}
      </label>
      <AppSelect
        v-else-if="field.kind === 'select'"
        :id="`source-option-${field.key}`"
        :model-value="String(modelValue[field.key] ?? '')"
        :label="field.label"
        :options="field.choices ?? []"
        @update:model-value="
          emit('update:modelValue', { ...modelValue, [field.key]: String($event) })
        "
      />
      <input
        v-else
        :id="`source-option-${field.key}`"
        class="glossary-form-control"
        :type="field.kind === 'number' ? 'number' : 'text'"
        :min="field.minimum ?? undefined"
        :max="field.maximum ?? undefined"
        :value="String(modelValue[field.key] ?? '')"
        :required="field.kind === 'number'"
        @input="update(field, $event)"
      />
      <p
        v-if="field.kind === 'schemas'"
        :id="`source-option-${field.key}-help`"
        class="glossary-form-message"
      >
        One schema name per line, preserving its original spelling. Leave empty for all accessible
        user schemas. Schema selection does not change the source's Data Domain.
      </p>
      <p v-if="field.help_text" class="glossary-form-message">{{ field.help_text }}</p>
    </div>
  </div>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped>
/* Keep optional scan switches beside their labels across desktop and narrow forms. */
.connector-checkbox {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
</style>
