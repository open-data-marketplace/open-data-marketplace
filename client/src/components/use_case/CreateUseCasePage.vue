<script setup lang="ts">
import type { User } from '../../services/auth';
import UseCaseEditor from './UseCaseEditor.vue';

defineProps<{ currentUser: User }>();
const emit = defineEmits<{ created: [id: number]; cancel: [] }>();
</script>

<template>
  <UseCaseEditor
    :current-user="currentUser"
    @created="emit('created', $event)"
    @cancel="emit('cancel')"
  />
</template>
