<script setup lang="ts">
import type { User } from '../../services/auth';
import DataProductEditor from './DataProductEditor.vue';

defineProps<{ productId: number; currentUser: User }>();
const emit = defineEmits<{ saved: []; cancel: [] }>();
</script>

<template>
  <DataProductEditor
    :product-id="productId"
    :current-user="currentUser"
    @saved="emit('saved')"
    @cancel="emit('cancel')"
  />
</template>
