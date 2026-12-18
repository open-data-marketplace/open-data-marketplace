<script setup lang="ts">
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { ref } from 'vue';
import { createTag, updateTag, slugFromName, type Tag } from '../../services/tags';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import './tags.css';
const props = defineProps<{ tag?: Tag }>();
const emit = defineEmits<{ close: []; saved: [] }>();
const name = ref(props.tag?.name ?? '');
const description = ref(props.tag?.description ?? '');
const color = ref(props.tag?.color ?? '');
const active = ref(props.tag?.is_active ?? true);
const saving = ref(false);
const error = ref('');
const defaultColor = getComputedStyle(document.documentElement)
  .getPropertyValue('--green-100')
  .trim();
async function save() {
  // Validate the compact form before asking the authoritative global administration API to save.
  if (saving.value) return;
  if (!name.value.trim()) {
    error.value = 'Enter a tag name.';
    return;
  }
  if (color.value && !/^#[\da-f]{6}$/i.test(color.value)) {
    error.value = 'Enter a six-digit hexadecimal color, such as #DCEEE3.';
    return;
  }
  saving.value = true;
  error.value = '';
  const values = {
    name: name.value.trim(),
    description: description.value || null,
    color: color.value || null,
    is_active: active.value,
  };
  try {
    if (props.tag) await updateTag(props.tag.id, values);
    else await createTag({ ...values, slug: slugFromName(values.name) });
    draftGuard.markSaved();
    emit('saved');
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to save this tag.';
  } finally {
    saving.value = false;
  }
}
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({
    name: name.value,
    description: description.value,
    color: color.value,
    active: active.value,
  }),
  { ready: () => true, busy: () => saving.value },
);
</script>
<template>
  <MarketplaceDialog
    entity-type="tag"
    :title="tag ? 'Edit tag' : 'Create tag'"
    description="This tag is shared across Marketplace."
    :busy="saving"
    @close="draftGuard.run(() => emit('close'))"
  >
    <form id="tag-definition-form" class="tag-definition-form" @submit.prevent="save">
      <label class="tag-field"
        >Name <input v-model="name" autofocus required maxlength="256" :disabled="saving"
      /></label>
      <label class="tag-field"
        >Description
        <textarea v-model="description" rows="3" maxlength="500" :disabled="saving"></textarea>
      </label>
      <div class="tag-field">
        <label for="tag-hex">Color (optional)</label>
        <div class="tag-color-field">
          <input
            aria-label="Choose tag color"
            type="color"
            :value="color || defaultColor"
            :disabled="saving"
            @input="color = ($event.target as HTMLInputElement).value"
          /><input
            id="tag-hex"
            v-model="color"
            maxlength="7"
            placeholder="#RRGGBB"
            :disabled="saving"
          /><button
            v-if="color"
            type="button"
            class="tag-button"
            :disabled="saving"
            @click="color = ''"
          >
            Clear
          </button>
        </div>
      </div>
      <label class="tag-check"
        ><input v-model="active" type="checkbox" :disabled="saving" /> Active</label
      >
      <p class="tag-message">
        Inactive tags stay on existing entities and cannot be newly assigned.
      </p>
      <p v-if="error" class="tag-error" role="alert">{{ error }}</p>
    </form>
    <template #footer
      ><button
        class="tag-button"
        type="button"
        :disabled="saving"
        @click="draftGuard.run(() => emit('close'))"
      >
        Cancel</button
      ><button
        class="tag-button tag-button--primary"
        type="submit"
        form="tag-definition-form"
        :disabled="saving"
      >
        {{ saving ? 'Saving…' : tag ? 'Save tag' : 'Create tag' }}
      </button></template
    >
  </MarketplaceDialog>
</template>
<style scoped>
.tag-definition-form {
  display: grid;
  gap: var(--space-4);
}
</style>
