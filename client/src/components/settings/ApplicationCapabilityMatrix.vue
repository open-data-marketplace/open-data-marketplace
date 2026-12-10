<script setup lang="ts">
import { computed, ref, useId, type Component } from 'vue';
import {
  BookOpen,
  Database,
  Network,
  Package,
  Scan,
  ShieldCheck,
  TriangleAlert,
  Users,
  Folder,
  ExternalLink,
} from '@lucide/vue';
import type { ApplicationApiPermissionGroup } from '../../services/generated/application_api_permission_group';
import { permissionClosure } from '../../services/applicationPermissionSelection';
import ApplicationCapabilityOption from './ApplicationCapabilityOption.vue';
import ApplicationApiDetailsDialog from './ApplicationApiDetailsDialog.vue';

const props = defineProps<{
  groups: ApplicationApiPermissionGroup[];
  selected: string[];
  disabled: boolean;
}>();
const emit = defineEmits<{ toggle: [code: string, selected: boolean] }>();
const search = ref('');
const selectedOnly = ref(false);
const details = ref<ApplicationApiPermissionGroup | null>(null);
const id = useId();
const actions = computed(() => {
  // Keep the familiar columns while automatically accommodating any additional server action classification.
  const found = new Set<string>(
    props.groups.flatMap((group) => group.permissions.map((permission) => permission.action)),
  );
  return [
    'read',
    'write',
    'publish',
    ...Array.from(found).filter((action) => !['read', 'write', 'publish'].includes(action)),
  ];
});
const visible = computed(() => {
  // Filtering changes presentation only; saved and unsaved selections stay in the owning form.
  const query = search.value.trim().toLocaleLowerCase();
  return props.groups
    .map((group) => ({
      ...group,
      permissions: group.permissions.filter(
        (permission) =>
          (!selectedOnly.value || props.selected.includes(permission.code)) &&
          (!query ||
            `${group.label} ${permission.label} ${permission.description} ${permission.code}`
              .toLocaleLowerCase()
              .includes(query)),
      ),
    }))
    .filter((group) => group.permissions.length);
});
const selectable = computed(
  () =>
    new Set(
      props.groups
        .flatMap((group) => group.permissions)
        .filter((permission) => permissionClosure(props.groups, permission.code) !== null)
        .map((permission) => permission.code),
    ),
);

function actionLabel(action: string) {
  // Unknown future classifications retain their own column instead of being recategorized as write authority.
  return action.charAt(0).toUpperCase() + action.slice(1).replace(/_/g, ' ');
}
const businessIcons: Record<string, Component> = {
  assets: Database,
  products: Package,
  glossaries: BookOpen,
  responsibilities: Users,
  lineage: Network,
  quality: ShieldCheck,
  issues: TriangleAlert,
  scanning: Scan,
};
function icon(code: string) {
  // Known business areas share established icons; a new area remains usable without a component change.
  return businessIcons[code] ?? Folder;
}
function openDetails(code: string) {
  // API inspection always shows the complete authoritative group, regardless of current matrix filters.
  details.value = props.groups.find((group) => group.code === code) ?? null;
}
</script>

<template>
  <div class="capability-matrix">
    <div class="capability-matrix__filters">
      <label :for="`${id}-search`" class="sr-only">Search API permissions</label>
      <input
        :id="`${id}-search`"
        v-model="search"
        type="search"
        placeholder="Search permissions…"
        :disabled="disabled"
      />
      <label class="capability-matrix__selected"
        ><input v-model="selectedOnly" type="checkbox" :disabled="disabled" />Selected only</label
      >
      <button
        v-if="search || selectedOnly"
        type="button"
        class="text-link"
        @click="
          search = '';
          selectedOnly = false;
        "
      >
        Clear filters
      </button>
    </div>
    <div
      class="capability-matrix__scroll"
      role="region"
      aria-label="API permission matrix"
      tabindex="0"
    >
      <table>
        <caption class="sr-only">
          Individual application API capabilities by business area and action. Additional source and
          workflow restrictions still apply.
        </caption>
        <colgroup>
          <col class="capability-matrix__area-column" />
          <col v-for="action in actions" :key="action" />
          <col class="capability-matrix__details-column" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Business area</th>
            <th v-for="action in actions" :key="action" scope="col">
              {{ actionLabel(action)
              }}<span v-if="action === 'write'" class="capability-matrix__explanation">
                (create &amp; maintain)</span
              ><span v-else-if="action === 'publish'" class="capability-matrix__explanation">
                (make available)</span
              >
            </th>
            <th scope="col"><span class="sr-only">API details</span></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="group in visible"
            :key="group.code"
            :class="{ 'capability-matrix__scanning': group.code === 'scanning' }"
          >
            <th scope="row">
              <span class="capability-matrix__area"
                ><span class="capability-matrix__icon"
                  ><component :is="icon(group.code)" aria-hidden="true" /></span
                ><span
                  >{{ group.label
                  }}<small v-if="group.code === 'scanning'">Queues catalog scans</small></span
                ></span
              >
            </th>
            <td v-for="action in actions" :key="action">
              <ApplicationCapabilityOption
                v-for="permission in group.permissions.filter(
                  (permission) => permission.action === action,
                )"
                :key="permission.code"
                :permission="permission"
                :selected="selected.includes(permission.code)"
                :disabled="disabled || !selectable.has(permission.code)"
                @toggle="(code, value) => emit('toggle', code, value)"
              />
              <span
                v-if="!group.permissions.some((permission) => permission.action === action)"
                class="capability-matrix__none"
                aria-label="Not applicable"
                >—</span
              >
            </td>
            <td class="capability-matrix__details">
              <button
                type="button"
                class="text-link"
                :aria-label="`View affected APIs for ${group.label}`"
                @click="openDetails(group.code)"
              >
                View affected APIs <ExternalLink aria-hidden="true" />
              </button>
            </td>
          </tr>
          <tr v-if="!visible.length">
            <td :colspan="actions.length + 2" class="capability-matrix__empty">
              No permissions match these filters. Your selections are unchanged.
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <ApplicationApiDetailsDialog
      v-if="details"
      :group="details"
      :selected="selected"
      @close="details = null"
    />
  </div>
</template>

<style scoped>
.capability-matrix {
  display: grid;
  min-inline-size: 0;
  gap: var(--space-3);
}
.capability-matrix__filters {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--font-size-caption);
}
.capability-matrix__filters > input {
  flex: 1;
  min-inline-size: var(--table-action-width);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.capability-matrix__selected {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}
.capability-matrix__selected input {
  margin: 0;
  accent-color: var(--action-bg);
}
.capability-matrix__scroll {
  min-inline-size: 0;
  max-inline-size: 100%;
  overflow-x: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.capability-matrix table {
  inline-size: 100%;
  min-inline-size: var(--editor-form-max-width);
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.capability-matrix__area-column {
  inline-size: 18%;
}
.capability-matrix__details-column {
  inline-size: 15%;
}
.capability-matrix th,
.capability-matrix td {
  padding: var(--space-2);
  border-block-end: var(--border-width) solid var(--border-default);
  text-align: start;
  vertical-align: top;
}
.capability-matrix thead th {
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.capability-matrix tbody tr:last-child > * {
  border-block-end: 0;
}
.capability-matrix tbody th {
  position: sticky;
  inset-inline-start: 0;
  z-index: 1;
  background: var(--bg-surface);
  font-weight: var(--font-weight-semibold);
}
.capability-matrix tbody tr:hover > * {
  background: var(--bg-hover);
}
.capability-matrix__area {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding-block: var(--space-1);
  overflow-wrap: anywhere;
}
.capability-matrix__icon {
  display: grid;
  place-items: center;
  flex: none;
  inline-size: calc(var(--space-5) + var(--space-1));
  block-size: calc(var(--space-5) + var(--space-1));
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}
.capability-matrix__icon svg {
  inline-size: var(--icon-size-small);
  block-size: var(--icon-size-small);
}
.capability-matrix__area small {
  display: block;
  margin-block-start: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: normal;
}
.capability-matrix__explanation {
  font-size: var(--font-size-badge);
  font-weight: normal;
}
.capability-matrix__scanning > * {
  border-block-start: var(--space-1) solid var(--border-subtle);
}
.capability-matrix__none {
  color: var(--fg-muted);
}
.capability-matrix__details .text-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font: inherit;
  text-align: start;
}
.capability-matrix__details svg {
  inline-size: var(--icon-size-small);
  block-size: var(--icon-size-small);
  flex: none;
}
.capability-matrix__empty {
  padding: var(--space-5);
  color: var(--fg-secondary);
}
.capability-matrix :is(input, button, .capability-matrix__scroll):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>
