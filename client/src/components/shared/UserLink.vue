<script setup lang="ts">
import InitialsAvatar from './InitialsAvatar.vue';
import { Bot } from '@lucide/vue';

withDefaults(
  defineProps<{
    userId?: number | string | null;
    displayName: string;
    showAvatar?: boolean;
    disabled?: boolean;
    isAgent?: boolean;
  }>(),
  { userId: null, showAvatar: false, disabled: false, isAgent: false },
);
</script>

<template>
  <a
    v-if="userId !== null && userId !== undefined && !disabled && !isAgent"
    class="user-link"
    :href="`#users/${userId}`"
    :aria-label="`View ${displayName}'s profile`"
  >
    <InitialsAvatar v-if="showAvatar" :name="displayName" size="small" />
    <span>{{ displayName }}</span>
  </a>
  <span v-else class="user-link user-link--static" :title="isAgent ? 'External agent' : undefined">
    <!-- Agent identities remain distinct from human profiles, even when their numeric IDs coincide. -->
    <InitialsAvatar v-if="showAvatar && isAgent" :name="displayName" size="small">
      <Bot class="icon-small" />
    </InitialsAvatar>
    <InitialsAvatar v-else-if="showAvatar" :name="displayName" size="small" />
    <span v-if="isAgent" class="sr-only">External agent: </span>
    <span>{{ displayName }}</span>
  </span>
</template>

<style scoped>
.user-link {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  text-decoration: none;
  overflow-wrap: anywhere;
}

.user-link:hover:not(.user-link--static) {
  text-decoration: underline;
  text-underline-offset: 2px;
}

.user-link:focus-visible {
  border-radius: var(--radius-sm);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.user-link--static {
  color: inherit;
}
</style>
