<script setup lang="ts">
import type { User } from '../../services/auth';
import DataProductEditor from './DataProductEditor.vue';

defineProps<{ currentUser: User }>();
const emit = defineEmits<{ created: [id: number]; cancel: [] }>();
</script>

<template>
  <DataProductEditor
    :current-user="currentUser"
    @created="emit('created', $event)"
    @cancel="emit('cancel')"
  />
</template>
