<script setup lang="ts">
import sprite from '../../assets/marketplace-icons.svg?no-inline';

defineProps<{ name: string }>();
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" aria-hidden="true">
    <use :href="`${sprite}#${name}`" />
  </svg>
</template>
