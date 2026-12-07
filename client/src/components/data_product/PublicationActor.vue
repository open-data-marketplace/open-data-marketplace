<script setup lang="ts">
import UserLink from '../shared/UserLink.vue';
defineProps<{ displayName?: string | null; userId?: number | null }>();
</script>

<template>
  <UserLink
    v-if="userId && displayName"
    :user-id="userId"
    :display-name="displayName"
    show-avatar
  />
  <span v-else>{{ displayName || 'Unavailable' }}</span>
</template>
