<script setup lang="ts">
import { computed } from 'vue';
import { ExternalLink } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import type { ApplicationApiPermissionGroup } from '../../services/generated/application_api_permission_group';

const props = defineProps<{ group: ApplicationApiPermissionGroup; selected: string[] }>();
const emit = defineEmits<{ close: [] }>();
const documentation = computed(() => {
  // Method/path links resolve through the deployed OpenAPI document, including future operations.
  const operations = props.group.permissions.flatMap((permission) => permission.operations);
  const entry = operations[0];
  return `#developer-portal?section=reference${entry ? `&operation=${encodeURIComponent(`${entry.method.toLowerCase()}:${entry.path}`)}` : ''}`;
});
</script>

<template>
  <MarketplaceDialog
    :title="`${group.label} API access`"
    description="Capabilities and operations in the current API catalogue."
    wide
    @close="emit('close')"
  >
    <p class="api-details__scope">
      Permissions apply only within the accountable Data Domain. Ownership, source grants and
      workflow requirements continue to apply.
    </p>
    <section
      v-for="permission in group.permissions"
      :key="permission.code"
      class="api-details__capability"
    >
      <header>
        <h3>{{ permission.label }}</h3>
        <span>{{
          !permission.available
            ? 'Not available yet'
            : selected.includes(permission.code)
              ? 'Selected'
              : 'Not selected'
        }}</span>
      </header>
      <p>{{ permission.description }}</p>
      <p v-if="permission.requires.length" class="api-details__scope">
        Requires: {{ permission.requires.join(', ') }}
      </p>
      <ul v-if="permission.operations.length">
        <li
          v-for="operation in permission.operations"
          :key="`${operation.method} ${operation.path}`"
        >
          <strong>{{ operation.method }}</strong
          ><code>{{ operation.path }}</code>
        </li>
      </ul>
      <p v-else class="api-details__scope">
        {{
          permission.available
            ? 'Supports the related authorized workflow; no standalone operation.'
            : 'No application API operations are available.'
        }}
      </p>
    </section>
    <template #footer>
      <a :href="documentation" target="_blank" rel="noopener" class="button button-secondary"
        >Developer portal <ExternalLink aria-hidden="true"
      /></a>
      <button type="button" class="button button-primary" autofocus @click="emit('close')">
        Done
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.api-details__scope {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.api-details__capability {
  padding-block-start: var(--space-3);
  border-block-start: var(--border-width) solid var(--border-default);
}
.api-details__capability header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.api-details__capability h3 {
  margin: 0;
  font-size: var(--font-size-small);
}
.api-details__capability header span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.api-details__capability p {
  margin-block: var(--space-2);
  line-height: var(--line-height-body);
  font-size: var(--font-size-small);
}
.api-details__capability ul {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-3) 0;
  list-style: none;
}
.api-details__capability li {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.api-details__capability code {
  min-inline-size: 0;
  overflow-wrap: anywhere;
}
.api-details__capability strong {
  color: var(--link-color);
}
.button svg {
  inline-size: var(--icon-size-small);
  block-size: var(--icon-size-small);
}
</style>
