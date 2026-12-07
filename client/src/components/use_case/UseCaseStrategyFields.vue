<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import { getStrategicDrivers, type UseCaseWrite } from '../../services/useCases';
import type { StrategicDriverResponse } from '../../services/generated/strategic_driver_response';
import { importanceLevels } from './strategyPresentation';

// Keep all inputs in the existing editor draft so failed saves preserve the author's assessment.
const form = defineModel<UseCaseWrite>({ required: true });
defineProps<{ saving: boolean; error?: string }>();
const drivers = ref<StrategicDriverResponse[]>([]);
const loadError = ref(false);
const loading = ref(false);
const importance = computed({
  get: () => form.value.strategic_importance ?? '',
  set: (value) => {
    form.value.strategic_importance = value || null;
  },
});
const options = [
  { value: '' as const, label: 'Not yet assessed' },
  ...Object.entries(importanceLevels).map(([value, info]) => ({
    value: value as keyof typeof importanceLevels,
    label: info.label,
    description: info.description,
  })),
];
const required = computed(() => importance.value === 'critical' || importance.value === 'high');
async function loadDrivers() {
  // Catalogue failure must not clear stored selections or block unrelated editor work.
  loading.value = true;
  loadError.value = false;
  try {
    drivers.value = await getStrategicDrivers();
  } catch {
    loadError.value = true;
  } finally {
    loading.value = false;
  }
}
onMounted(loadDrivers);
</script>

<template>
  <section class="strategy-fields" aria-labelledby="strategy-title">
    <h3 id="strategy-title">Strategic importance</h3>
    <p>Assess business criticality separately from quantitative and qualitative business value.</p>
    <AppSelect
      id="use-case-strategic-importance"
      v-model="importance"
      label="Strategic importance"
      :options="options"
      :disabled="saving"
    />
    <p v-if="importance" class="strategy-help">{{ importanceLevels[importance].description }}</p>
    <fieldset :disabled="saving || loading">
      <legend>Strategic drivers <span class="strategy-help">(select all that apply)</span></legend>
      <p v-if="loading" role="status">Loading strategic drivers…</p>
      <p v-if="loadError" role="alert">
        Strategic drivers could not be loaded.
        <button type="button" class="secondary-button" @click="loadDrivers">Retry</button>
      </p>
      <div class="strategy-drivers">
        <label v-for="driver in drivers" :key="driver.code"
          ><input v-model="form.strategic_drivers" type="checkbox" :value="driver.code" />{{
            driver.name
          }}</label
        >
      </div>
    </fieldset>
    <div class="glossary-form-field">
      <label for="use-case-strategic-justification"
        >Strategic justification <span v-if="required">(required)</span></label
      >
      <textarea
        id="use-case-strategic-justification"
        v-model="form.strategic_justification"
        class="glossary-form-control glossary-form-control--textarea"
        rows="3"
        :required="required"
        :disabled="saving"
        :aria-invalid="error ? true : undefined"
        :aria-describedby="error ? 'strategy-error' : 'strategy-justification-help'"
      />
      <p id="strategy-justification-help" class="strategy-help">
        Explain why this importance and these drivers apply. Required for High and Critical.
      </p>
      <p v-if="error" id="strategy-error" class="glossary-edit-error" role="alert">{{ error }}</p>
    </div>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.strategy-fields {
  display: grid;
  gap: var(--space-3);
  margin-block: var(--space-6);
  padding-block: var(--space-4);
  border-block: 1px solid var(--border-subtle);
}
.strategy-fields h3,
.strategy-fields p {
  margin: 0;
}
.strategy-help {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.strategy-fields fieldset {
  min-width: 0;
  margin: 0;
  padding: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.strategy-drivers {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr));
  gap: var(--space-3);
}
.strategy-drivers label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.strategy-drivers input {
  accent-color: var(--brand-orange);
}
</style>
