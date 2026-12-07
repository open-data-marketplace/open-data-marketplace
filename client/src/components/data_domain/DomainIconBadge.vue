<script setup lang="ts">
import EntityIconBadge from '../shared/EntityIconBadge.vue';

withDefaults(defineProps<{ icon?: string | null; size?: 'small' | 'medium' | 'large' }>(), {
  size: 'medium',
});
</script>

<template>
  <EntityIconBadge
    :class="['domain-icon-badge', `domain-icon-badge--${size}`]"
    entity-type="data_domain"
    :size="size"
  />
</template>
