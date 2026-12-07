<script setup lang="ts">
import { ArrowRight, Box, Database, FileText, UserRound } from '@lucide/vue';
import type { SourceCollection } from '../../services/generated/source_collection';
import type { BusinessOriginOwner } from '../../services/generated/business_origin_owner';
import UserLink from '../shared/UserLink.vue';

defineProps<{
  local?: boolean;
  definition: string | null | undefined;
  collection: SourceCollection;
  domain: SourceCollection;
  owner: BusinessOriginOwner;
  version?: number | null;
  status?: string;
  sourceId?: number;
}>();
</script>

<template>
  <section class="business-definition-panel" :class="{ 'business-definition-panel--local': local }">
    <header>
      <h3>
        {{ local ? 'Local definition (domain-specific)' : 'Original definition (authoritative)' }}
      </h3>
      <span class="business-definition-panel__origin"
        >{{ local ? 'In' : 'From' }} {{ collection.name }}</span
      >
    </header>
    <p v-if="definition?.trim()" class="business-definition-panel__text">{{ definition }}</p>
    <div v-else class="business-definition-panel__empty" role="status">
      <p>No local definition has been provided.</p>
      <p>
        This reference currently uses the authoritative definition without additional
        domain-specific context.
      </p>
    </div>
    <dl>
      <div>
        <dt><Box aria-hidden="true" />Collection</dt>
        <dd>
          <a :href="`#business-layer/collections/${collection.id}`">{{ collection.name }}</a>
        </dd>
      </div>
      <div>
        <dt><Database aria-hidden="true" />Data domain</dt>
        <dd>
          <a :href="`#domains/${domain.id}`">{{ domain.name }}</a>
        </dd>
      </div>
      <div>
        <dt><UserRound aria-hidden="true" />{{ local ? 'Collection owner' : 'Owner' }}</dt>
        <dd><UserLink :user-id="owner.id" :display-name="owner.display_name" /></dd>
      </div>
      <div>
        <dt><FileText aria-hidden="true" />{{ local ? 'Local version' : 'Version' }}</dt>
        <dd>
          {{
            local
              ? 'Not independently versioned'
              : version
                ? `${version} (${status})`
                : 'Not published'
          }}
        </dd>
      </div>
    </dl>
    <a
      v-if="sourceId"
      class="business-definition-panel__action"
      :href="`#business-terms/${sourceId}`"
      >View original item <ArrowRight aria-hidden="true"
    /></a>
    <slot name="action" />
  </section>
</template>

<style scoped>
.business-definition-panel {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid color-mix(in srgb, var(--status-success) 14%, var(--bg-surface));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--status-success-bg) 35%, var(--bg-surface));
  --definition-accent: var(--status-success);
}
.business-definition-panel--local {
  --definition-accent: var(--status-info);
  border-color: color-mix(in srgb, var(--status-info) 12%, var(--bg-surface));
  background: color-mix(in srgb, var(--status-info-bg) 35%, var(--bg-surface));
}
header {
  display: flex;
  flex-wrap: wrap;
  align-items: start;
  justify-content: space-between;
  gap: var(--space-2);
}
h3 {
  margin: 0;
  color: var(--definition-accent);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.business-definition-panel__origin {
  max-width: 100%;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--definition-accent) 8%, transparent);
  color: var(--definition-accent);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.business-definition-panel__text,
.business-definition-panel__empty {
  margin: var(--space-3) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.business-definition-panel__empty p {
  margin: 0 0 var(--space-2);
  white-space: normal;
}
.business-definition-panel dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-2);
  margin: var(--space-4) 0 0;
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.business-definition-panel dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.8fr) minmax(0, 1fr);
  gap: var(--space-3);
}
.business-definition-panel dt {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-muted);
}
.business-definition-panel dt,
.business-definition-panel dd {
  min-width: 0;
  margin: 0;
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
}
a {
  color: var(--link-color);
  text-decoration: none;
}
a:hover {
  text-decoration: underline;
}
.business-definition-panel__action {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-4);
  color: var(--status-info);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
</style>
