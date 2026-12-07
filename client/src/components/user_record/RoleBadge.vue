<script setup lang="ts">
import { USER_ROLE_LABELS, type User } from '../../services/auth';

defineProps<{ role: User['role'] }>();
</script>

<template>
  <span class="user-role-badge">{{ USER_ROLE_LABELS[role] }}</span>
</template>

<style scoped>
.user-role-badge {
  display: inline-flex;
  min-height: 26px;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-hover);
  font-size: var(--font-size-badge);
  font-weight: 600;
}
</style>
