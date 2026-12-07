<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { getPermissionReference } from '../../services/authorization';
import type { PermissionReference } from '../../services/generated/permission_reference';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import RetryNotice from '../shared/RetryNotice.vue';

const reference = ref<PermissionReference>();
const loading = ref(false);
const failed = ref(false);
const selected = ref('');
const experience = computed(() =>
  reference.value?.experiences.find(({ label }) => label === selected.value),
);
// Show the application group when actions in the selected experience use those responsibilities.
const showApplicationRoles = computed(() => {
  const technical = reference.value?.roles.filter(({ scope }) => scope === 'application') ?? [];
  return experience.value?.actions.some(({ grants, conditions }) =>
    technical.some(({ id }) => grants.includes(id) || id in conditions),
  );
});
const groups = computed(() =>
  [
    {
      label: 'Platform roles',
      roles: reference.value?.roles.filter(({ scope }) => scope === 'platform') ?? [],
    },
    {
      label: 'Data Domain responsibilities',
      roles: reference.value?.roles.filter(({ scope }) => scope === 'data_domain') ?? [],
    },
    ...(showApplicationRoles.value
      ? [
          {
            label: 'Application responsibilities',
            roles: reference.value?.roles.filter(({ scope }) => scope === 'application') ?? [],
          },
        ]
      : []),
  ].filter(({ roles: members }) => members.length > 0),
);
const roles = computed(() => groups.value.flatMap(({ roles: members }) => members));
const options = computed(
  () => reference.value?.experiences.map(({ label }) => ({ label, value: label })) ?? [],
);

async function loadReference() {
  // Start with Business Terms and let administrators compare the other experiences in place.
  loading.value = true;
  failed.value = false;
  try {
    reference.value = await getPermissionReference();
    selected.value = reference.value.experiences[0]?.label ?? '';
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}
onMounted(loadReference);
</script>

<template>
  <section class="role-permissions" aria-label="Role permission reference" :aria-busy="loading">
    <p v-if="loading" role="status">Loading role permissions…</p>
    <RetryNotice
      v-else-if="failed"
      message="Role permissions could not be loaded."
      @retry="loadReference"
    />
    <template v-else-if="experience">
      <header class="permission-heading">
        <div>
          <h2>{{ experience.label }}</h2>
          <p>
            {{
              experience.scope_note ??
              'Data Domain responsibilities apply within the assigned domain.'
            }}
          </p>
        </div>
        <!-- Give long experience names room in the menu, including on narrow screens. -->
        <MarketplaceSelectFilter
          v-model="selected"
          label="Marketplace experience"
          :options="options"
          menu-width="content"
          wrap-labels
        />
      </header>
      <MarketplaceTableSurface
        compact
        class="permission-matrix"
        :class="{ 'permission-matrix--application': showApplicationRoles }"
        :label="`${experience.label} permissions`"
      >
        <colgroup>
          <col class="permission-actions" />
        </colgroup>
        <colgroup v-for="group in groups" :key="group.label" :span="group.roles.length" />
        <thead>
          <tr>
            <th scope="col" rowspan="2">Action</th>
            <th
              v-for="group in groups"
              :key="group.label"
              scope="colgroup"
              :colspan="group.roles.length"
            >
              {{ group.label }}
            </th>
          </tr>
          <tr>
            <th v-for="role in roles" :key="role.id" scope="col">{{ role.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="action in experience.actions" :key="action.name">
            <th scope="row">
              {{ action.label }}
            </th>
            <td v-for="role in roles" :key="role.id">
              <template v-if="action.grants.includes(role.id)">
                <span class="permission-grant" aria-hidden="true">✓</span>
                <span class="sr-only">Granted</span>
              </template>
              <span v-else-if="action.conditions[role.id]" class="permission-condition">
                {{ action.conditions[role.id] }}
              </span>
              <template v-else>
                <span aria-hidden="true">—</span>
                <span class="sr-only">No grant from this role</span>
              </template>
            </td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <div class="permission-notes">
        <p>
          <span class="permission-grant" aria-hidden="true">✓</span> Granted
          <span aria-hidden="true"> · — </span> No grant from this role
        </p>
        <p v-if="experience.actions.some(({ conditions }) => Object.keys(conditions).length)">
          Labeled cells show the extra access condition, such as a named owner or assigned approver.
        </p>
        <p>Resource visibility, lifecycle state, and contribution settings can affect access.</p>
        <details v-if="experience.actions.some(({ context }) => context)">
          <summary>Additional access conditions</summary>
          <ul>
            <template v-for="action in experience.actions" :key="action.name">
              <li v-if="action.context">
                <strong>{{ action.label }}.</strong> {{ action.context }}
              </li>
            </template>
          </ul>
        </details>
      </div>
      <section
        v-if="experience.agent_roles?.length"
        class="application-permissions"
        aria-labelledby="agent-permissions-heading"
      >
        <h3 id="agent-permissions-heading">External agent roles and tool grants</h3>
        <MarketplaceTableSurface compact label="External agent role and grant examples">
          <colgroup>
            <col class="application-permissions__action" />
            <col />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Agent role</th>
              <th scope="col">Example tool grants</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="role in experience.agent_roles" :key="role.label">
              <th scope="row">
                {{ role.label }}
                <p>{{ role.context }}</p>
              </th>
              <td>
                <ul>
                  <li v-for="grant in role.example_grants" :key="grant">
                    <code>{{ grant }}</code>
                  </li>
                </ul>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <p class="agent-permissions-note">
          See Settings → External agents for the complete tool catalogue and configured grants.
        </p>
      </section>
      <!-- Token grants describe automation authority without adding an application role to the human matrix. -->
      <section
        v-if="experience.application_actions?.length"
        class="application-permissions"
        aria-labelledby="application-permissions-heading"
      >
        <h3 id="application-permissions-heading">External application permissions</h3>
        <MarketplaceTableSurface compact label="External application grant requirements">
          <colgroup>
            <col class="application-permissions__action" />
            <col />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Operation</th>
              <th scope="col">Required token grants</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="action in experience.application_actions" :key="action.name">
              <th scope="row">
                {{ action.label }}
                <p>{{ action.context }}</p>
              </th>
              <td>
                <ul>
                  <li v-for="grant in action.required_grants" :key="grant">
                    <code>{{ grant }}</code>
                  </li>
                </ul>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
      </section>
    </template>
    <p v-else>No role permissions are available.</p>
  </section>
</template>

<style scoped>
.role-permissions {
  padding-block: var(--layout-section-gap);
  color: var(--fg-secondary);
}
.permission-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.permission-heading h2 {
  margin: 0;
  color: var(--fg-primary);
}
.permission-heading p {
  margin: var(--space-1) 0 0;
}
.permission-actions {
  width: 23%;
}
.permission-matrix :deep(.marketplace-table) {
  /* Keep the longest role label legible while the shared table scrolls on narrow screens. */
  min-width: 56rem;
}
.permission-matrix--application :deep(.marketplace-table) {
  /* Preserve readable role headings as the wider technical matrix scrolls. */
  min-width: 82rem;
}
.permission-matrix--application :deep(thead tr:nth-child(2) th) {
  padding-inline: var(--space-2);
}
.permission-matrix--application .permission-actions {
  width: 18%;
}
.permission-matrix :deep(th[rowspan]),
.permission-matrix :deep(th[scope='row']) {
  position: sticky;
  inset-inline-start: 0;
  background: var(--bg-surface);
}
.role-permissions :deep(th),
.role-permissions :deep(td) {
  font-size: var(--font-size-small);
}
.role-permissions :deep(th) {
  height: auto;
  color: var(--fg-primary);
}
.permission-matrix :deep(th:not(:first-child)),
.permission-matrix :deep(thead tr:nth-child(2) th),
.permission-matrix :deep(td) {
  text-align: center;
}
.role-permissions :deep([scope='colgroup'] + [scope='colgroup']) {
  border-inline-start: 1px solid var(--border-subtle);
}
.role-permissions :deep(tbody tr:last-child th) {
  border-bottom: 0;
}
.permission-notes {
  display: grid;
  gap: var(--space-2);
  margin-top: var(--space-4);
  font-size: var(--font-size-small);
}
.permission-notes p {
  margin: 0;
}
.permission-grant {
  color: var(--status-success);
  font-weight: var(--font-weight-semibold);
}
/* Emphasize role conditions alongside granted cells without relying on color. */
.permission-condition {
  color: var(--fg-primary);
  font-weight: var(--font-weight-medium);
}
/* Keep token grant identifiers readable without widening the page on mobile. */
.application-permissions {
  margin-block-start: var(--layout-section-gap);
}
.application-permissions h3 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
}
.application-permissions__action {
  width: 58%;
}
.application-permissions :deep(.marketplace-table) {
  min-width: 0;
}
.application-permissions th,
.application-permissions td {
  vertical-align: top;
}
.application-permissions p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-weight: normal;
}
.application-permissions .agent-permissions-note {
  margin-top: var(--space-2);
}
.application-permissions ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
</style>
