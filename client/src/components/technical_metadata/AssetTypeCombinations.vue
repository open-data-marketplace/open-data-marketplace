<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ArrowRight, Plus } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AssetType } from '../../services/assetTypes';
import type { AssetTypeCombination } from '../../services/assetRelationshipTypes';

const props = withDefaults(
  defineProps<{
    modelValue: AssetTypeCombination[];
    assetTypes: AssetType[];
    readonly?: boolean;
    disabled?: boolean;
  }>(),
  { readonly: false, disabled: false },
);
const emit = defineEmits<{
  'update:modelValue': [value: AssetTypeCombination[]];
  pending: [value: boolean];
}>();
const adding = ref(false);
watch(adding, (value) => emit('pending', value));
const sourceId = ref<number | null>(null);
const targetId = ref<number | null>(null);
const error = ref('');
const options = computed(() =>
  props.assetTypes.map((type) => ({
    value: type.id,
    label: `${type.name}${type.is_active ? '' : ' (Inactive)'}`,
  })),
);
const nameFor = (id: number) =>
  props.assetTypes.find((type) => type.id === id)?.name ?? `Asset type #${id}`;

function add() {
  error.value = '';
  if (sourceId.value === null || targetId.value === null) {
    error.value = 'Select both a source and a target Asset Type.';
    return;
  }
  if (
    props.modelValue.some(
      (pair) =>
        pair.source_asset_type_id === sourceId.value &&
        pair.target_asset_type_id === targetId.value,
    )
  ) {
    error.value = 'This source and target combination already exists.';
    return;
  }
  emit('update:modelValue', [
    ...props.modelValue,
    {
      source_asset_type_id: sourceId.value,
      target_asset_type_id: targetId.value,
    },
  ]);
  sourceId.value = null;
  targetId.value = null;
  adding.value = false;
}
</script>

<template>
  <section
    class="asset-type-combinations"
    :class="{ 'asset-type-combinations--readonly': readonly }"
    aria-label="Allowed asset type combinations"
  >
    <h4>Allowed asset type combinations</h4>
    <p>Define which source and target Asset Types may use this relationship.</p>
    <p v-if="!modelValue.length" class="combinations-unrestricted">
      No combinations configured. This relationship type is unrestricted: any source and target
      Asset Types are allowed.
    </p>
    <template v-else>
      <div class="combination-headings" aria-hidden="true">
        <span>Source Asset Type</span><span /><span>Target Asset Type</span
        ><span v-if="!readonly" />
      </div>
      <ul class="combination-list">
        <li
          v-for="pair in modelValue"
          :key="`${pair.source_asset_type_id}-${pair.target_asset_type_id}`"
          class="combination-row"
        >
          <span>{{ nameFor(pair.source_asset_type_id) }}</span>
          <ArrowRight aria-hidden="true" />
          <span class="sr-only">to</span>
          <span>{{ nameFor(pair.target_asset_type_id) }}</span>
          <button
            v-if="!readonly"
            class="secondary-button"
            type="button"
            :disabled="disabled"
            :aria-label="`Remove ${nameFor(pair.source_asset_type_id)} to ${nameFor(pair.target_asset_type_id)}`"
            @click="
              emit(
                'update:modelValue',
                modelValue.filter((item) => item !== pair),
              )
            "
          >
            Remove
          </button>
        </li>
      </ul>
      <p>
        {{ modelValue.length }}
        {{ modelValue.length === 1 ? 'allowed combination' : 'allowed combinations' }}
      </p>
    </template>
    <template v-if="!readonly">
      <p class="combination-help">
        Combinations are directional. Removing every combination makes this relationship type
        unrestricted.
      </p>
      <button
        v-if="!adding"
        class="secondary-button"
        type="button"
        :disabled="disabled || !assetTypes.length"
        @click="adding = true"
      >
        <Plus aria-hidden="true" /> Add combination
      </button>
      <div v-else class="combination-editor">
        <AppSelect
          id="relationship-source-type"
          v-model="sourceId"
          label="Source Asset Type"
          :options="options"
          :disabled="disabled"
          placeholder="Select asset type"
          searchable
          required
        />
        <ArrowRight class="combination-editor__arrow" aria-hidden="true" />
        <AppSelect
          id="relationship-target-type"
          v-model="targetId"
          label="Target Asset Type"
          :options="options"
          :disabled="disabled"
          placeholder="Select asset type"
          searchable
          required
        />
        <div class="combination-editor__actions">
          <button class="secondary-button" type="button" :disabled="disabled" @click="add">
            Add
          </button>
          <button
            class="secondary-button"
            type="button"
            :disabled="disabled"
            @click="
              adding = false;
              error = '';
            "
          >
            Cancel combination
          </button>
        </div>
        <p v-if="error" class="glossary-edit-error" role="alert">
          {{ error }}
        </p>
      </div>
    </template>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.asset-type-combinations {
  min-width: 0;
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
}
.asset-type-combinations h4 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
}
.asset-type-combinations p {
  margin: var(--space-2) 0 var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.combination-list {
  list-style: none;
  padding: 0;
  margin: 0;
}
.combination-row,
.combination-headings {
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--icon-size-control) minmax(0, 1fr) var(--space-10);
  align-items: center;
  gap: var(--space-3);
}
.asset-type-combinations--readonly .combination-row,
.asset-type-combinations--readonly .combination-headings {
  grid-template-columns: minmax(0, 1fr) var(--icon-size-control) minmax(0, 1fr);
}
.combination-row {
  padding-block: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.combination-row > span {
  overflow-wrap: anywhere;
}
.combination-headings {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.combination-row svg,
.combination-editor__arrow {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--fg-secondary);
}
.asset-type-combinations .secondary-button {
  min-height: var(--space-7);
}
.secondary-button svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.combination-editor {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  gap: var(--space-3);
  align-items: end;
}
.combination-editor__arrow {
  margin-bottom: var(--space-3);
}
.combination-editor__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  grid-column: 1 / -1;
}
.combination-editor .glossary-edit-error {
  grid-column: 1 / -1;
  margin: 0;
}
@media (max-width: 700px) {
  .combination-editor {
    grid-template-columns: minmax(0, 1fr);
  }
  .combination-editor__arrow {
    margin: 0;
  }
  .combination-headings {
    display: none;
  }
  .combination-row {
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  }
  .combination-row button {
    grid-column: 1 / -1;
    justify-self: end;
  }
}
</style>
