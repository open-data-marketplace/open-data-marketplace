<script setup lang="ts">
import { Plus, Sparkles } from '@lucide/vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import GlossaryImportExportMenu from './GlossaryImportExportMenu.vue';

defineProps<{
  collectionContext?: boolean;
  canCreate: boolean;
  canManage: boolean;
  exporting: boolean;
}>();
const emit = defineEmits<{
  create: [];
  ai: [];
  taxonomy: [];
  excel: [];
  export: [];
}>();
</script>

<template>
  <MarketplaceActionsMenu
    :label="collectionContext ? 'Objects & attributes actions' : 'Business terms actions'"
    mobile-align="right"
  >
    <template #label>Add / import</template>
    <button
      v-if="canCreate"
      class="action-item"
      role="menuitem"
      type="button"
      @click="emit('create')"
    >
      <Plus aria-hidden="true" /><span>{{
        collectionContext ? 'Add an object or attribute' : 'Add business term'
      }}</span>
    </button>
    <button v-if="canCreate" class="action-item" role="menuitem" type="button" @click="emit('ai')">
      <Sparkles aria-hidden="true" /><span>{{
        collectionContext ? 'Add objects & attributes (AI)' : 'Add multiple terms (AI)'
      }}</span>
    </button>
    <GlossaryImportExportMenu
      embedded
      :can-manage="canManage"
      :exporting="exporting"
      @taxonomy="emit('taxonomy')"
      @excel="emit('excel')"
      @export="emit('export')"
    />
  </MarketplaceActionsMenu>
</template>
