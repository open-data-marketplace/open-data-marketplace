<script setup lang="ts">
// Announce deferred content and provide a local recovery action when its download fails.
defineProps<{ failed: boolean }>();
defineEmits<{ reload: [] }>();
</script>

<template>
  <div class="async-content-state" :role="failed ? 'alert' : 'status'" aria-live="polite">
    <p>
      {{
        failed
          ? 'This content could not be loaded. Reload the page to try again. Unsaved changes will be lost.'
          : 'Loading content…'
      }}
    </p>
    <button v-if="failed" class="button button-secondary" type="button" @click="$emit('reload')">
      Reload page
    </button>
  </div>
</template>

<style scoped>
.async-content-state {
  padding: var(--space-5);
}
</style>
