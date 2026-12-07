<script setup lang="ts">
import { computed } from 'vue';
import { ChevronRight, Database, ExternalLink } from '@lucide/vue';
import type { ApplicationDomain } from '../../services/applicationDomains';
import type { ExplorerSource } from '../../services/sourceSystems';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import UserLink from '../shared/UserLink.vue';

const props = defineProps<{
  domain: ApplicationDomain;
  ownerName: string;
  children: ApplicationDomain[];
  sourceSystems: ExplorerSource[];
  sourcesUnavailable: boolean;
}>();
const emit = defineEmits<{
  selectChild: [domainId: number];
  viewDetails: [domainId: number];
}>();

const associatedSources = computed(() =>
  props.sourceSystems.filter((source) => source.application_domain_id === props.domain.id),
);
const visibleSources = computed(() => associatedSources.value.slice(0, 5));
const sourceCount = computed(
  () => props.domain.source_system_count ?? associatedSources.value.length,
);
</script>

<template>
  <aside class="application-domain-details" aria-label="Selected application domain details">
    <header class="application-domain-details__header">
      <EntityIconBadge entity-type="application_domain" size="medium" />
      <h2 :title="domain.name">{{ domain.name }}</h2>
      <span class="application-domain-details__owner-label">Application domain</span>
    </header>

    <section class="application-domain-details__section" aria-labelledby="domain-owner-title">
      <h3 id="domain-owner-title">Owner</h3>
      <UserLink
        :user-id="domain.application_domain_owner_id"
        :display-name="ownerName"
        show-avatar
      />
    </section>

    <section class="application-domain-details__metrics" aria-label="Direct associations">
      <article class="application-domain-details__metric">
        <Database :size="17" aria-hidden="true" />
        <strong>{{
          sourcesUnavailable && domain.source_system_count == null ? '—' : sourceCount
        }}</strong>
        <span>Source systems</span>
      </article>
      <p
        v-if="sourcesUnavailable && domain.source_system_count == null"
        class="application-domain-details__note"
        role="status"
      >
        Source-system totals are unavailable.
      </p>
      <p v-else class="application-domain-details__note">Direct associations</p>
    </section>

    <section class="application-domain-details__section">
      <h3>Description</h3>
      <p class="application-domain-details__description">
        {{ domain.description || 'No description available.' }}
      </p>
    </section>

    <section class="application-domain-details__section">
      <h3>
        Child domains <span>({{ children.length }})</span>
      </h3>
      <p v-if="children.length === 0" class="application-domain-details__empty">
        This domain has no child domains.
      </p>
      <ul v-else class="application-domain-details__links">
        <li v-for="child in children" :key="child.id">
          <button type="button" @click="emit('selectChild', child.id)">
            <EntityIconBadge entity-type="application_domain" size="small" />
            <span>{{ child.name }}</span>
            <ChevronRight :size="16" aria-hidden="true" />
          </button>
        </li>
      </ul>
    </section>

    <section class="application-domain-details__section">
      <h3>
        Related source systems <span>({{ sourceCount }})</span>
      </h3>
      <p
        v-if="
          domain.source_system_count != null && sourceCount > 0 && associatedSources.length === 0
        "
        class="application-domain-details__empty"
      >
        View domain details to browse the associated source systems.
      </p>
      <p v-else-if="sourcesUnavailable" class="application-domain-details__empty">
        Source systems could not be loaded.
      </p>
      <p v-else-if="associatedSources.length === 0" class="application-domain-details__empty">
        No source systems are assigned directly to this domain.
      </p>
      <ul v-else class="application-domain-details__links">
        <li v-for="source in visibleSources" :key="source.id">
          <span class="application-domain-details__source">
            <Database :size="15" aria-hidden="true" />
            <span>{{ source.name }}</span>
          </span>
        </li>
      </ul>
      <p
        v-if="associatedSources.length > visibleSources.length"
        class="application-domain-details__more"
      >
        And {{ associatedSources.length - visibleSources.length }} more
      </p>
    </section>

    <footer class="application-domain-details__footer">
      <button type="button" @click="emit('viewDetails', domain.id)">
        <ExternalLink :size="16" aria-hidden="true" /> View domain details
      </button>
    </footer>
  </aside>
</template>

<style scoped src="./applicationDomainDetails.css"></style>
