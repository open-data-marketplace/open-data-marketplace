<script setup lang="ts">
import type { User } from '../../services/auth';
import BusinessTermEditorPage from './BusinessTermEditorPage.vue';

defineProps<{ currentUser: User; initialGlossaryId: number | null }>();
const emit = defineEmits<{ created: []; cancel: [] }>();
</script>

<template>
  <BusinessTermEditorPage
    :current-user="currentUser"
    :initial-glossary-id="initialGlossaryId ?? undefined"
    @created="emit('created')"
    @cancel="emit('cancel')"
  />
</template>
