<script setup lang="ts">
import { computed } from 'vue';
import { experienceRouteEnabled } from '../../services/experienceState';
import type { User } from '../../services/auth';
import { canReadMaturity } from '../../services/auth';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import {
  primaryNavigation,
  dropdownNavigation,
  type NavigationItem,
} from './marketplaceNavigation';
const props = defineProps<{
  user?: User;
  publicMode?: boolean;
  agentAvailable: boolean;
  canManageSourceSystems: boolean;
}>();
defineEmits<{ navigate: [route: string]; settings: [] }>();
// Personal and administrative destinations retain the same availability as the account navigation.
const additional = computed(() =>
  [
    ...(props.user
      ? [
          { label: 'My requests', route: 'requests' },
          { label: 'My tasks', route: 'my-tasks' },
          { label: 'My data products', route: 'products?mine=true' },
          { label: 'Recent activity', route: 'activity' },
          { label: 'Data Use Contracts', route: 'data-use-contracts' },
        ]
      : []),
    ...(props.agentAvailable ? [{ label: 'Ask the Agent', route: 'ask-the-agent' }] : []),
    ...(props.canManageSourceSystems
      ? [{ label: 'Manage source systems', route: 'admin/technical-metadata/source-systems' }]
      : []),
    ...(canReadMaturity(props.user)
      ? [
          {
            label: 'Data management maturity',
            route: 'data-management-maturity',
            icon: 'chart',
          },
        ]
      : []),
    ...(props.user?.role === 'admin'
      ? [
          { label: 'Manage users', route: 'users' },
          { label: 'Manage domains', route: 'admin/domains' },
          { label: 'Manage application domains', route: 'admin/application-domains' },
        ]
      : []),
  ].filter((item) => experienceRouteEnabled(item.route)),
);
const groups = computed<{ label: string; items: readonly NavigationItem[] }[]>(() =>
  [{ label: 'Marketplace', items: primaryNavigation }, ...dropdownNavigation]
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => experienceRouteEnabled(item.route ?? '')),
    }))
    .filter((group) => group.items.length),
);
</script>
<template>
  <section class="app-container section-directory">
    <AppBreadcrumb :items="[{ label: 'All sections', current: true }]" />
    <!-- The navigation index shares the catalogue's page-title hierarchy. -->
    <h1 class="page-header__title">All Marketplace sections</h1>
    <p>Explore the catalogue and the tools available to your account.</p>
    <section v-for="group in groups" :key="group.label">
      <h2>{{ group.label }}</h2>
      <div class="section-directory__links">
        <a
          v-for="item in group.items"
          :key="item.section"
          :href="item.route ? `#${item.route}` : undefined"
          @click.prevent="item.route && $emit('navigate', item.route)"
        >
          <EntityIcon v-if="item.entityType" :entity-type="item.entityType" size="md" />
          <MarketplaceIcon v-else-if="item.icon" :name="item.icon" />
          <span
            ><strong>{{ item.label }}</strong
            ><small v-if="item.description">{{ item.description }}</small></span
          >
        </a>
      </div>
    </section>
    <section v-if="additional.length">
      <h2>Account and tools</h2>
      <div class="section-directory__links">
        <a
          v-for="item in additional"
          :key="item.route"
          :href="`#${item.route}`"
          @click.prevent="$emit('navigate', item.route)"
          >{{ item.label }}</a
        ><button v-if="user?.role === 'admin'" type="button" @click="$emit('settings')">
          Settings
        </button>
      </div>
    </section>
  </section>
</template>
<style scoped>
.section-directory {
  padding-block: var(--space-5);
}
.section-directory h2 {
  margin-top: var(--space-6);
}
.section-directory__links {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
  gap: var(--space-3);
}
.section-directory__links a,
.section-directory__links button {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-heading);
  text-align: left;
}
.section-directory__links small {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.section-directory__links :is(a, button):hover:not(:disabled) {
  background: var(--bg-subtle);
}
.section-directory__links :is(a, button):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.section-directory__links button:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
}
</style>
