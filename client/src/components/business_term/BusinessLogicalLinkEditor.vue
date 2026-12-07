<script setup lang="ts">
import { ref } from 'vue';
import type { BusinessTerm } from '../../services/businessTerms';
import {
  getBusinessLogicalEditor,
  searchBusinessLogicalOptions,
  updateBusinessLogicalLink,
} from '../../services/businessLogicalLinks';
import LogicalRepresentationEditor from '../shared/LogicalRepresentationEditor.vue';

defineProps<{ term: BusinessTerm; disabled?: boolean }>();
const emit = defineEmits<{ busy: [value: boolean] }>();
const editor = ref<InstanceType<typeof LogicalRepresentationEditor> | null>(null);
// Business governance keeps its existing API while both reverse editors reuse the same controls and draft handling.
const api = {
  read: getBusinessLogicalEditor,
  search: searchBusinessLogicalOptions,
  save: updateBusinessLogicalLink,
};
// Publication of a changed business kind must still review an incompatible unsaved logical selection.
defineExpose({
  confirmKindChange: () => editor.value?.confirmKindChange() ?? Promise.resolve(true),
});
</script>

<template>
  <LogicalRepresentationEditor
    ref="editor"
    :identity="term.id"
    contribution-resource="business_term"
    :attribute="term.kind === 'business_attribute'"
    :api="api"
    details-label="business details"
    id-prefix="business-logical"
    :disabled="disabled"
    @busy="emit('busy', $event)"
  />
</template>
