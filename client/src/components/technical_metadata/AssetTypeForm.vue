<script setup lang="ts">
import { ref } from 'vue';
import EntityIconField from '../shared/EntityIconField.vue';
import { DATA_PRODUCT_ICONS, DEFAULT_DATA_PRODUCT_ICON } from '../data_product/dataProductIcons';
import type { AssetTypeCreate, AssetTypeUpdate } from '../../services/assetTypes';
import type { AssetType } from '../../services/assetTypes';
import { createAssetType, updateAssetType } from '../../services/assetTypes';

const props = defineProps<{ assetType: AssetType | null }>();
const emit = defineEmits<{ saved: []; cancel: [] }>();

const form = ref({
  name: props.assetType?.name ?? '',
  code: props.assetType?.code ?? '',
  description: props.assetType?.description ?? '',
  icon: props.assetType?.icon ?? DEFAULT_DATA_PRODUCT_ICON,
  is_active: props.assetType?.is_active ?? true,
  sort_order: props.assetType?.sort_order ?? 0,
});
const saving = ref(false);
const error = ref('');

async function save() {
  saving.value = true;
  error.value = '';
  const description = form.value.description.trim() || null;
  try {
    if (props.assetType) {
      const payload: AssetTypeUpdate = {
        name: form.value.name.trim(),
        description,
        icon: form.value.icon,
        is_active: props.assetType.is_system_default ? true : form.value.is_active,
        sort_order: form.value.sort_order,
      };
      await updateAssetType(props.assetType.id, payload);
    } else {
      const payload: AssetTypeCreate = {
        code: form.value.code.trim(),
        name: form.value.name.trim(),
        description,
        icon: form.value.icon,
        is_active: form.value.is_active,
        sort_order: form.value.sort_order,
      };
      await createAssetType(payload);
    }
    emit('saved');
  } catch {
    error.value = 'Asset type could not be saved. Check the details and try again.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <form class="asset-type-form" :aria-busy="saving" @submit.prevent="save">
    <div class="glossary-form-grid">
      <div class="glossary-form-field">
        <label for="asset-type-name">Name <span aria-hidden="true">*</span></label>
        <input
          id="asset-type-name"
          v-model="form.name"
          class="glossary-form-control"
          maxlength="255"
          required
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field">
        <label for="asset-type-code">Code <span aria-hidden="true">*</span></label>
        <input
          id="asset-type-code"
          v-model="form.code"
          class="glossary-form-control"
          maxlength="100"
          pattern="[a-z][a-z0-9_]*"
          title="Lowercase letters, digits and underscores, starting with a letter"
          :disabled="saving || !!assetType"
          :required="!assetType"
        />
        <p class="glossary-form-message">
          {{
            assetType
              ? 'Stable machine identifier; it cannot be changed after creation.'
              : 'Use lowercase letters, digits and underscores, starting with a letter.'
          }}
        </p>
      </div>
      <div class="glossary-form-field glossary-form-field--full">
        <label id="asset-type-icon-label">Icon</label>
        <EntityIconField
          v-model="form.icon"
          :icons="DATA_PRODUCT_ICONS"
          label="asset type icon"
          title="Choose an asset type icon"
          helper-text="Select an icon from the Marketplace icon library."
          :default-icon="DEFAULT_DATA_PRODUCT_ICON"
          labelled-by="asset-type-icon-label"
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field glossary-form-field--full">
        <label for="asset-type-description">Description</label>
        <textarea
          id="asset-type-description"
          v-model="form.description"
          class="glossary-form-control glossary-form-control--textarea"
          rows="3"
          :disabled="saving"
        />
      </div>
      <div class="glossary-form-field">
        <label for="asset-type-sort-order">Sort order</label>
        <input
          id="asset-type-sort-order"
          v-model.number="form.sort_order"
          class="glossary-form-control"
          type="number"
          step="1"
          required
          :disabled="saving"
        />
      </div>
      <div v-if="assetType" class="glossary-form-field">
        <label>System default</label>
        <span class="asset-type-form__read-only">{{
          assetType.is_system_default ? 'Yes' : 'No'
        }}</span>
      </div>
      <div class="glossary-form-field asset-type-form__active">
        <input
          id="asset-type-active"
          v-model="form.is_active"
          type="checkbox"
          :disabled="saving || !!assetType?.is_system_default"
        />
        <label for="asset-type-active">Active</label>
        <p v-if="assetType?.is_system_default" class="glossary-form-message">
          System default asset types must remain active.
        </p>
      </div>
    </div>

    <p v-if="error" class="glossary-edit-error" role="alert">
      {{ error }}
    </p>

    <footer class="glossary-form-actions">
      <button class="secondary-button" type="button" :disabled="saving" @click="emit('cancel')">
        Cancel
      </button>
      <button class="save-button" type="submit" :disabled="saving">
        {{ saving ? 'Saving...' : assetType ? 'Save changes' : 'Create asset type' }}
      </button>
    </footer>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.asset-type-form {
  padding: var(--space-5);
}
.asset-type-form__read-only {
  min-height: var(--form-control-height);
  display: flex;
  align-items: center;
  color: var(--fg-secondary);
}
.asset-type-form__active {
  grid-template-columns: auto 1fr;
  align-items: center;
  justify-content: start;
}
.asset-type-form__active p {
  grid-column: 1 / -1;
  margin: 0;
}
.asset-type-form__active label {
  margin: 0;
}

@media (max-width: 700px) {
  .asset-type-form {
    padding: var(--space-4);
  }
}
</style>
