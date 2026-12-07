<script setup lang="ts">
import type { User } from '../../services/auth';
import UseCaseEditor from './UseCaseEditor.vue';

defineProps<{ useCaseId: number; currentUser: User }>();
const emit = defineEmits<{ saved: []; cancel: [] }>();
</script>

<template>
  <UseCaseEditor
    :use-case-id="useCaseId"
    :current-user="currentUser"
    @saved="emit('saved')"
    @cancel="emit('cancel')"
  />
</template>
