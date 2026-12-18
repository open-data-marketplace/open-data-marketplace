<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { Database, Plus, Search, Users } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { publishedSourceRules } from '../../services/sourceScanPolicies';
import type { PublishedSourceRules } from '../../services/generated/published_source_rules';
import type { PublishedSourceRule } from '../../services/generated/published_source_rule';
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read';

const props = defineProps<{ source: SourceSystemDetailRead; creatableRuleKeys: string[] }>();
const emit = defineEmits<{ close: []; create: [key: string] }>();
const result = ref<PublishedSourceRules>();
const loading = ref(true);
const error = ref('');
const search = ref('');
let alive = true;
interface LogicalRuleRow {
  key: string;
  rule: PublishedSourceRule;
  targets: PublishedSourceRule[];
  assignment?: PublishedSourceRule;
  groups: PublishedSourceRule['filter_groups'];
}
function sameTarget(scope: PublishedSourceRule, assignment: PublishedSourceRule) {
  // A shared logical key joins only matching target records, including exact bulk selections.
  return (
    scope.kind === assignment.kind &&
    (scope.match ?? 'exact') === (assignment.match ?? 'exact') &&
    scope.pattern === assignment.pattern &&
    (scope.parent_identity ?? null) === (assignment.parent_identity ?? null) &&
    (scope.enabled !== false) === (assignment.enabled !== false)
  );
}
const logicalRules = computed<LogicalRuleRow[]>(() => {
  // Display one business decision per logical key; preserve independent and legacy unlinked assignments.
  const rules = result.value?.rules ?? [];
  const grouped = new Map<string, PublishedSourceRule[]>();
  for (const rule of rules.filter((rule) => rule.category === 'scope')) {
    const key = rule.logical_key ? `logical:${rule.logical_key}` : `scope:${rule.id}`;
    const targets = grouped.get(key) ?? [];
    targets.push(rule);
    grouped.set(key, targets);
  }
  const consumed = new Set<PublishedSourceRule>();
  const combined: LogicalRuleRow[] = [];
  for (const [key, targets] of grouped) {
    const rule = targets[0];
    const assignments = rule.logical_key
      ? rules.filter(
          (candidate) =>
            candidate.category === 'domain' && candidate.logical_key === rule.logical_key,
        )
      : [];
    const assignment = assignments[0];
    const paired =
      rule.action === 'include' &&
      assignment &&
      assignments.length === targets.length &&
      targets.every((target) => assignments.some((candidate) => sameTarget(target, candidate))) &&
      assignments.every(
        (candidate) =>
          candidate.action === assignment.action &&
          candidate.domain_name === assignment.domain_name,
      );
    const groups = new Map<number, PublishedSourceRule['filter_groups'][number]>();
    for (const entry of [...targets, ...(paired ? assignments : [])])
      for (const group of entry.filter_groups) groups.set(group.id, group);
    if (paired) for (const entry of assignments) consumed.add(entry);
    combined.push({
      key,
      rule,
      targets,
      assignment: paired ? assignment : undefined,
      groups: [...groups.values()],
    });
  }
  for (const rule of rules.filter((rule) => rule.category === 'domain' && !consumed.has(rule)))
    combined.push({ key: `domain:${rule.id}`, rule, targets: [rule], groups: rule.filter_groups });
  return combined;
});
const rows = computed(() => {
  // Search combined scope, assignment destinations and group names without changing logical totals.
  const query = search.value.trim().toLocaleLowerCase();
  return logicalRules.value.filter((row) =>
    [
      row.rule.name,
      row.rule.kind,
      row.rule.match,
      ...row.targets.map((target) => target.pattern),
      action(row),
      row.assignment?.domain_name ?? row.rule.domain_name,
      ...row.groups.map((group) => group.name),
    ]
      .join(' ')
      .toLocaleLowerCase()
      .includes(query),
  );
});
function action(row: LogicalRuleRow) {
  // Inclusion and assignment are one operation; standalone historical assignments remain explicit.
  return row.assignment
    ? 'Include & assign'
    : row.rule.category === 'domain'
      ? 'Assign'
      : row.rule.action === 'include'
        ? 'Include'
        : 'Exclude';
}
function tone(row: LogicalRuleRow) {
  // Combined inclusion keeps its scan-scope color while the destination remains a separate column.
  return row.rule.category === 'domain'
    ? 'info'
    : row.rule.action === 'include'
      ? 'success'
      : 'danger';
}
async function load() {
  // Failed association reads stay errors rather than suggesting teams are unassigned.
  loading.value = true;
  error.value = '';
  try {
    const response = await publishedSourceRules(props.source.id);
    if (alive) result.value = response;
  } catch (caught) {
    if (alive)
      error.value = caught instanceof Error ? caught.message : 'Unable to load published rules.';
  } finally {
    if (alive) loading.value = false;
  }
}
onMounted(load);
onBeforeUnmount(() => {
  alive = false;
});
</script>

<template>
  <MarketplaceDialog
    class="source-rules-dialog"
    title="Source-level rules"
    widescreen
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="source-rules-title">
        <span class="source-rules-icon"><Database :size="28" aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">Source-level rules</h2>
          <p>{{ source.name }}</p>
        </div>
      </div>
      <MarketplaceStatusBadge v-if="result?.policy_id" label="Published" tone="success" />
    </template>
    <div class="source-rules-context">
      Managed by administrators <span aria-hidden="true">·</span> Source Application Domain:
      {{ source.application_domain_name ?? 'Not assigned' }}
    </div>
    <p class="source-rules-explanation">
      Filter Groups inherit the scope and assignment of their connected inclusion rule. Authorized
      users may add exclusion filters.
    </p>
    <p v-if="loading" role="status">Loading published rules…</p>
    <div v-else-if="error" role="alert" class="source-rules-error">
      <p>{{ error }}</p>
      <button class="button button-secondary" type="button" @click="load">Retry</button>
    </div>
    <template v-else>
      <div class="source-rules-toolbar">
        <h3>
          Published rules <span class="source-rules-count">{{ logicalRules.length }}</span>
        </h3>
        <label class="source-rules-search"
          ><Search :size="18" aria-hidden="true" />
          <input
            v-model="search"
            type="search"
            aria-label="Search published rules"
            placeholder="Search published rules"
          />
        </label>
      </div>
      <div
        class="source-rules-table"
        tabindex="0"
        role="region"
        aria-label="Published source-level rules"
      >
        <table>
          <thead>
            <tr>
              <th scope="col">Rule</th>
              <th scope="col">Target</th>
              <th scope="col">Match</th>
              <th scope="col">Expression</th>
              <th scope="col">Action</th>
              <th scope="col">Data Domain</th>
              <th scope="col">Filter Group</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in rows"
              :key="row.key"
              :class="{ 'source-rules-associated': row.groups.length }"
            >
              <th scope="row">
                {{ row.rule.name }}<small v-if="row.rule.enabled === false">Disabled</small>
              </th>
              <td class="source-rules-capitalize">{{ row.rule.kind }}</td>
              <td class="source-rules-capitalize">{{ row.rule.match }}</td>
              <td>
                <div class="source-rules-expressions">
                  <code v-for="target in row.targets" :key="target.id">{{ target.pattern }}</code>
                </div>
                <small v-if="row.rule.parent_identity">Within {{ row.rule.parent_identity }}</small>
              </td>
              <td><MarketplaceStatusBadge :label="action(row)" :tone="tone(row)" /></td>
              <td>{{ row.assignment?.domain_name ?? row.rule.domain_name ?? '—' }}</td>
              <td>
                <div v-if="row.groups.length" class="source-rules-teams">
                  <a
                    v-for="group in row.groups"
                    :key="group.id"
                    :href="`#admin/technical-metadata/source-systems/${source.id}/filter-groups?group=${group.id}`"
                    ><Users :size="16" aria-hidden="true" />{{ group.name }}</a
                  >
                </div>
                <button
                  v-else-if="
                    row.rule.category === 'scope' &&
                    row.rule.action === 'include' &&
                    row.rule.enabled !== false &&
                    row.rule.logical_key &&
                    creatableRuleKeys.includes(row.rule.logical_key)
                  "
                  class="source-rules-create"
                  type="button"
                  :aria-label="`Create Filter Group for ${row.rule.name}`"
                  @click="emit('create', row.rule.logical_key!)"
                >
                  <Plus aria-hidden="true" />Create Filter Group</button
                ><span v-else>—</span>
              </td>
            </tr>
            <tr v-if="!rows.length">
              <td colspan="7" class="source-rules-empty">
                {{
                  logicalRules.length
                    ? 'No published rules match your search.'
                    : 'No source-level rules have been published.'
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <template #footer>
      <div class="source-rules-footer">
        <strong>{{
          result
            ? `${logicalRules.length} published ${logicalRules.length === 1 ? 'rule' : 'rules'} · Read only`
            : 'Read only'
        }}</strong
        ><small v-if="result">— No connected Filter Group</small>
      </div>
      <button class="button button-secondary" type="button" @click="emit('close')">Close</button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
/* Keep long rule sets inside the modal while retaining the approved header and footer. */
.source-rules-dialog {
  width: calc(100vw - var(--space-10) * 3);
  max-width: var(--layout-container-wide);
  max-height: calc(100dvh - var(--space-8));
}
.source-rules-dialog :deep(.tag-dialog__heading) {
  align-items: center;
}
.source-rules-dialog :deep(.tag-dialog__body) {
  gap: var(--space-3);
}
.source-rules-title {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex: 1;
  min-width: 0;
}
.source-rules-title p {
  overflow-wrap: anywhere;
  color: var(--fg-secondary);
}
.source-rules-title h2 {
  font-size: var(--font-size-section-title);
  line-height: var(--line-height-heading);
}
.source-rules-icon {
  display: grid;
  place-items: center;
  flex: none;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.source-rules-context {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-rules-context span {
  margin-inline: var(--space-2);
}
.source-rules-explanation {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-rules-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}
.source-rules-toolbar h3 {
  margin: 0;
  font-size: var(--font-size-body);
}
.source-rules-count {
  padding: var(--space-1) var(--space-2);
  margin-left: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  font-size: var(--font-size-caption);
}
.source-rules-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  color: var(--fg-secondary);
}
.source-rules-search input {
  width: 100%;
  min-width: 0;
  padding: var(--space-2) 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
}
.source-rules-table {
  overflow: auto;
  border-radius: var(--radius-sm);
}
.source-rules-table table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: var(--font-size-small);
}
.source-rules-table th,
.source-rules-table td {
  padding: calc(var(--space-1) / 2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  vertical-align: middle;
}
.source-rules-table tbody {
  line-height: 1.25;
}
.source-rules-table :deep(.marketplace-status-badge) {
  min-height: var(--space-4);
  line-height: 1.25;
}
.source-rules-table thead {
  background: var(--bg-subtle);
}
.source-rules-table thead th {
  padding-block: var(--space-2);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.source-rules-table tbody th {
  font-weight: 600;
}
.source-rules-table small {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.source-rules-table code {
  white-space: nowrap;
}
.source-rules-expressions {
  /* Bulk exact selections remain one logical row with every configured catalog name visible. */
  display: grid;
  gap: var(--space-1);
}
.source-rules-create {
  /* A restrained inline action keeps repeated creation links from setting the table row height. */
  display: inline-flex;
  min-height: var(--space-5);
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
  cursor: pointer;
}
.source-rules-create svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: none;
}
.source-rules-create:hover {
  background: var(--bg-hover);
  text-decoration: underline;
}
.source-rules-create:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.source-rules-capitalize {
  text-transform: capitalize;
}
.source-rules-associated {
  background: color-mix(
    in srgb,
    var(--brand-orange) var(--entity-accent-overview-strength),
    var(--bg-surface)
  );
}
.source-rules-teams {
  display: grid;
  gap: var(--space-1);
}
.source-rules-teams a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  text-decoration: underline;
}
.source-rules-teams svg {
  flex: none;
}
.source-rules-empty {
  text-align: center;
}
.source-rules-error {
  color: var(--status-danger);
}
.source-rules-footer {
  display: grid;
  flex: 1;
  gap: var(--space-1);
  font-size: var(--font-size-small);
}
.source-rules-footer small {
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
@media (max-width: 1024px) {
  .source-rules-dialog {
    width: calc(100vw - var(--space-4));
    max-height: calc(100dvh - var(--space-4));
  }
  .source-rules-search {
    width: 100%;
  }
  .source-rules-table table {
    min-width: var(--usage-review-dialog-width);
  }
}
@media (max-width: 640px) {
  .source-rules-dialog :deep(.tag-dialog__heading) {
    flex-wrap: wrap;
  }
  .source-rules-title {
    flex-basis: calc(100% - var(--space-10));
  }
  .source-rules-dialog :deep(.tag-dialog__heading > .marketplace-status-badge) {
    order: 3;
  }
}
</style>
