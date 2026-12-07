<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { ref } from 'vue';
import AssetTypeCombinations from './AssetTypeCombinations.vue';
import type { AssetType } from '../../services/assetTypes';
import {
  createAssetRelationshipType,
  updateAssetRelationshipType,
  type AssetRelationshipType,
  type AssetTypeCombination,
} from '../../services/assetRelationshipTypes';

const props = defineProps<{
  relationshipType: AssetRelationshipType | null;
  assetTypes: AssetType[];
}>();
const emit = defineEmits<{ saved: []; cancel: [] }>();
const form = ref({
  name: props.relationshipType?.name ?? '',
  code: props.relationshipType?.code ?? '',
  description: props.relationshipType?.description ?? '',
  allow_self: props.relationshipType?.allow_self ?? false,
  is_active: props.relationshipType?.is_active ?? true,
});
const constraints = ref<AssetTypeCombination[]>(
  props.relationshipType?.constraints.map((pair) => ({ ...pair })) ?? [],
);
const saving = ref(false);
const pendingCombination = ref(false);
const error = ref('');

async function save() {
  if (saving.value || pendingCombination.value) return;
  if (
    props.relationshipType?.is_active &&
    !form.value.is_active &&
    !(await confirmAction(
      `Deactivate ${props.relationshipType.name}? Existing relationships are kept.`,
      'Deactivate relationship type',
    ))
  )
    return;
  saving.value = true;
  error.value = '';
  const payload = {
    name: form.value.name.trim(),
    description: form.value.description.trim() || null,
    allow_self: form.value.allow_self,
    is_active: props.relationshipType?.is_system_default ? true : form.value.is_active,
    constraints: constraints.value,
  };
  try {
    if (props.relationshipType)
      await updateAssetRelationshipType(props.relationshipType.id, payload);
    else await createAssetRelationshipType({ ...payload, code: form.value.code.trim() });
    emit('saved');
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'Relationship type could not be saved. Try again.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <form class="relationship-type-form" :aria-busy="saving" @submit.prevent="save">
    <div class="glossary-form-grid">
      <div class="glossary-form-field">
        <label for="relationship-type-name">Name <span aria-hidden="true">*</span></label>
        <input
          id="relationship-type-name"
          v-model="form.name"
          class="glossary-form-control"
          maxlength="255"
          required
          :disabled="saving"
          pattern=".*\S.*"
        />
      </div>
      <div class="glossary-form-field">
        <label for="relationship-type-code">Code <span aria-hidden="true">*</span></label>
        <input
          id="relationship-type-code"
          v-model="form.code"
          class="glossary-form-control"
          maxlength="100"
          pattern="[a-z][a-z0-9_]*"
          title="Lowercase letters, digits and underscores, starting with a letter"
          :disabled="saving || !!relationshipType"
          :required="!relationshipType"
        />
        <p class="glossary-form-message">
          {{
            relationshipType
              ? 'Stable machine identifier; it cannot be changed after creation.'
              : 'Use a semantic code such as contains, not a source and target combination.'
          }}
        </p>
      </div>
      <div class="glossary-form-field glossary-form-field--full">
        <label for="relationship-type-description">Description</label>
        <textarea
          id="relationship-type-description"
          v-model="form.description"
          class="glossary-form-control glossary-form-control--textarea"
          rows="3"
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field relationship-type-form__checkbox">
        <input
          id="relationship-type-self"
          v-model="form.allow_self"
          type="checkbox"
          :disabled="saving"
          aria-describedby="relationship-type-self-help"
        />
        <label for="relationship-type-self">Allow self relationship</label>
        <p id="relationship-type-self-help" class="glossary-form-message">
          Allows an Asset to relate to itself. Different Assets of the same type may still relate.
          This setting cannot change while relationships use the type.
        </p>
      </div>
      <div class="glossary-form-field relationship-type-form__checkbox">
        <input
          id="relationship-type-active"
          v-model="form.is_active"
          type="checkbox"
          :disabled="saving || !!relationshipType?.is_system_default"
        />
        <label for="relationship-type-active">Active</label>
        <p v-if="relationshipType?.is_system_default" class="glossary-form-message">
          System default relationship types must remain active.
        </p>
      </div>
    </div>
    <AssetTypeCombinations
      v-model="constraints"
      :asset-types="assetTypes"
      :disabled="saving"
      @pending="pendingCombination = $event"
    />
    <p v-if="pendingCombination" class="glossary-form-message" role="status">
      Add or cancel the pending combination before saving.
    </p>
    <p v-if="error" class="glossary-edit-error" role="alert">
      {{ error }}
    </p>
    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button class="save-button" type="submit" :disabled="saving || pendingCombination">
        {{ saving ? 'Saving...' : relationshipType ? 'Save changes' : 'Create relationship type' }}
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.relationship-type-form {
  padding: var(--space-5);
}
.relationship-type-form__checkbox {
  grid-template-columns: auto 1fr;
  align-items: center;
  justify-content: start;
}
.relationship-type-form__checkbox p {
  grid-column: 1 / -1;
  margin: 0;
}
.relationship-type-form__checkbox label {
  margin: 0;
}
@media (max-width: 700px) {
  .relationship-type-form {
    padding: var(--space-4);
  }
}
</style>
