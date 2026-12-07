<script setup lang="ts">
import { Database, ExternalLink } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import UserLink from '../shared/UserLink.vue';
import type { ApplicationDomain } from '../../services/applicationDomains';
import { sourceTypeLabel, type ExplorerSource } from '../../services/sourceSystems';

withDefaults(
  defineProps<{
    source: ExplorerSource;
    domain?: ApplicationDomain;
    ownerName?: string;
    showDetailsAction?: boolean;
  }>(),
  { showDetailsAction: true },
);
defineEmits<{ viewDetails: []; selectDomain: [id: number] }>();
</script>
<template>
  <aside class="application-domain-details" aria-label="Selected source system details">
    <header class="application-domain-details__header">
      <EntityIconBadge entity-type="source_system" size="medium" />
      <h2 :title="source.name">{{ source.name }}</h2>
      <span class="application-domain-details__owner-label">Source system</span>
    </header>
    <section v-if="source.application_owner_id != null" class="application-domain-details__section">
      <h3>Application owner</h3>
      <UserLink
        :user-id="source.application_owner_id"
        :display-name="ownerName || 'View owner'"
        show-avatar
      />
    </section>
    <section class="application-domain-details__section">
      <h3>Status</h3>
      <p>{{ source.is_active ? 'Active' : 'Inactive' }}</p>
    </section>
    <section class="application-domain-details__section">
      <h3>Source type</h3>
      <p>{{ sourceTypeLabel(source.source_type) }}</p>
    </section>
    <section v-if="source.description != null" class="application-domain-details__section">
      <h3>Description</h3>
      <p class="application-domain-details__description">
        {{ source.description || 'No description available.' }}
      </p>
    </section>
    <section class="application-domain-details__section">
      <h3>Application domain</h3>
      <button
        v-if="domain"
        class="application-domain-details__domain-link"
        type="button"
        @click="$emit('selectDomain', domain.id)"
      >
        {{ domain.name }}
      </button>
      <p v-else class="application-domain-details__empty">No Application Domain</p>
    </section>
    <section v-if="source.data_domain_id !== undefined" class="application-domain-details__section">
      <h3>Data domain</h3>
      <p>
        {{
          source.data_domain_name ??
          (source.data_domain_id == null ? 'Enterprise Shared Capability' : 'View source details')
        }}
      </p>
    </section>
    <section v-if="source.asset_count !== undefined" class="application-domain-details__metrics">
      <article class="application-domain-details__metric">
        <Database :size="17" aria-hidden="true" /><strong>{{ source.asset_count }}</strong
        ><span>Data assets</span>
      </article>
    </section>
    <footer v-if="showDetailsAction" class="application-domain-details__footer">
      <button type="button" @click="$emit('viewDetails')">
        <ExternalLink :size="16" aria-hidden="true" />View source-system details
      </button>
    </footer>
  </aside>
</template>
<style scoped>
/* Source selections retain the existing domain panel's geometry and theme contract. */
@import './applicationDomainDetails.css';
.application-domain-details__domain-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.application-domain-details__domain-link:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
</style>
