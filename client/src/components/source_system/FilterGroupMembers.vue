<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import { ChevronDown, ChevronUp, Search, X } from '@lucide/vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { anchoredPanel } from '../shared/anchoredPanel';
import { useRetryableSearch } from '../../composables/useRetryableSearch';
import { searchGroupMemberOptions } from '../../services/sourceFilterGroups';
import type { GroupRead } from '../../services/generated/group_read';
import type { GroupMemberRead } from '../../services/generated/group_member_read';

const props = defineProps<{
  sourceId: number;
  group: GroupRead;
  modelValue: number[];
  busy: boolean;
}>();
const emit = defineEmits<{ 'update:modelValue': [ids: number[]]; save: [] }>();
const field = ref<HTMLElement>();
const input = ref<HTMLInputElement>();
const panel = ref<HTMLElement>();
const query = ref('');
const open = ref(false);
const active = ref(-1);
const id = useId();
const known = ref<Record<number, GroupMemberRead>>({});
const lookup = useRetryableSearch((term: string, signal) =>
  searchGroupMemberOptions(props.sourceId, props.group.id, term, signal),
);
const { loading, error } = lookup;
const candidates = computed(() =>
  (lookup.result.value?.items ?? []).filter(
    (person) => !person.is_disabled && !props.modelValue.includes(person.user_id),
  ),
);
const members = computed(() =>
  props.modelValue
    .map((userId) => known.value[userId])
    .filter((person): person is GroupMemberRead => !!person),
);
const changed = computed(
  () =>
    [...props.modelValue].sort().join(',') !==
    props.group.members
      .map((person) => person.user_id)
      .sort()
      .join(','),
);
watch(
  () => props.group.members,
  (people) => {
    // Current and newly selected identities remain readable after a search is cleared or replaced.
    for (const person of people) known.value[person.user_id] = person;
  },
  { immediate: true },
);
watch(lookup.result, (result) => {
  // Cache only bounded search results, rather than loading the complete user directory.
  for (const person of result?.items ?? []) known.value[person.user_id] = person;
  active.value = -1;
  void nextTick(position);
});
function context(person: GroupMemberRead) {
  // Multiple direct responsibilities are shown without assuming the group's domain is the user's domain.
  return (
    person.domains
      ?.map(
        (domain) =>
          `${domain.kind === 'data' ? 'Data domain' : 'Application domain'} · ${domain.name}`,
      )
      .join(' · ') || 'No domain assigned'
  );
}
function position() {
  // The dropdown follows its input and flips above it when the viewport has less room below.
  if (!open.value || !panel.value || !field.value) return;
  const anchor = field.value.getBoundingClientRect();
  const styles = getComputedStyle(panel.value);
  panel.value.style.width = `${anchor.width}px`;
  // Domain context can wrap, so measure four actual choices instead of clipping a fixed row estimate.
  const choices = [...panel.value.querySelectorAll<HTMLElement>('[role="option"]')].slice(0, 4);
  const borders = parseFloat(styles.borderTopWidth) + parseFloat(styles.borderBottomWidth);
  const chrome = parseFloat(styles.paddingTop) + parseFloat(styles.paddingBottom) + borders;
  const maximumHeight = choices.length
    ? choices.reduce((height, choice) => height + choice.getBoundingClientRect().height, chrome)
    : panel.value.scrollHeight + borders;

  const placed = anchoredPanel(
    anchor,
    anchor.width,
    maximumHeight,
    parseFloat(styles.getPropertyValue('--space-3')),
    parseFloat(styles.getPropertyValue('--space-1')),
    true,
  );
  Object.assign(panel.value.style, placed.style);
  panel.value.style.maxHeight = `${Math.min(parseFloat(placed.style.maxHeight), maximumHeight)}px`;
}
async function show() {
  // Opening the field starts a fresh enabled-user lookup; the persisted member list is never changed here.
  if (props.busy) return;
  if (!open.value) lookup.run(query.value);
  open.value = true;
  await nextTick();
  panel.value?.showPopover?.();
  position();
}
function close() {
  // Dismissal retains the search text and staged member choices while cancelling stale requests.
  panel.value?.hidePopover?.();
  open.value = false;
  active.value = -1;
  lookup.cancel();
}
function togglePicker() {
  // The chevron opens the same searchable field without moving keyboard focus into the result list.
  if (open.value) close();
  else {
    void show();
    input.value?.focus();
  }
}
function search() {
  // Delayed, cancellable typing prevents old results from replacing a newer query.
  void show();
  lookup.run(query.value, 250);
}
function add(person: GroupMemberRead) {
  // Add is a local selection; the existing Save authorized users action commits the reviewed list.
  if (props.busy || props.modelValue.includes(person.user_id) || props.modelValue.length >= 200)
    return;
  known.value[person.user_id] = person;
  emit('update:modelValue', [...props.modelValue, person.user_id]);
  active.value = -1;
  input.value?.focus();
  void nextTick(position);
}
function remove(userId: number) {
  // Removal updates the visible member list immediately and remains reversible until Save.
  emit(
    'update:modelValue',
    props.modelValue.filter((identity) => identity !== userId),
  );
}
function keydown(event: KeyboardEvent) {
  // Keep combobox navigation on the input; Enter adds the active person and Escape only closes the list.
  if (event.key === 'Escape' && open.value) {
    event.preventDefault();
    event.stopPropagation();
    close();
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    void show();
    const step = event.key === 'ArrowDown' ? 1 : -1;
    active.value = candidates.value.length
      ? active.value < 0
        ? step > 0
          ? 0
          : candidates.value.length - 1
        : (active.value + step + candidates.value.length) % candidates.value.length
      : -1;
    void nextTick(() =>
      document
        .getElementById(`${id}-option-${active.value}`)
        ?.scrollIntoView?.({ block: 'nearest' }),
    );
  } else if (event.key === 'Enter' && open.value) {
    event.preventDefault();
    const person = candidates.value[active.value < 0 ? 0 : active.value];
    if (person) add(person);
  } else if (event.key === 'Tab') close();
}
function outside(event: Event) {
  // Clicking another control closes the floating list without discarding staged authorization changes.
  if (
    event.target instanceof Node &&
    !field.value?.contains(event.target) &&
    !panel.value?.contains(event.target)
  )
    close();
}
function stopListening() {
  // Removed or hidden fields must not retain page-wide event listeners.
  document.removeEventListener('pointerdown', outside);
  window.removeEventListener('scroll', position, true);
  window.removeEventListener('resize', position);
}
watch(open, (value) => {
  stopListening();
  if (!value) return;
  document.addEventListener('pointerdown', outside);
  window.addEventListener('scroll', position, true);
  window.addEventListener('resize', position);
});
watch([loading, error], () => {
  void nextTick(position);
});
onBeforeUnmount(stopListening);
</script>
<template>
  <section aria-label="Authorized users" class="mg-card mg-members">
    <h3>Authorized users</h3>
    <p>
      These users may validate and save additional exclusions. Membership does not grant source
      configuration or membership administration.
    </p>
    <div class="mg-members-current">
      <h4>Current members ({{ members.length }})</h4>
      <ul v-if="members.length" class="mg-members-list">
        <li v-for="person in members" :key="person.user_id" class="mg-members-row">
          <InitialsAvatar :name="person.name" />
          <strong>{{ person.name }}</strong>
          <div class="mg-member-domains">
            <MarketplaceStatusBadge
              v-for="domain in person.domains ?? []"
              :key="`${domain.kind}-${domain.id}`"
              :label="`${domain.kind === 'data' ? 'Data domain' : 'Application domain'} · ${domain.name}`"
              tone="info"
            />
            <small v-if="!person.domains?.length">No domain assigned</small>
            <small v-if="person.is_disabled">Account disabled</small>
          </div>
          <button
            v-if="group.capabilities.administer"
            class="mg-member-remove"
            type="button"
            :aria-label="`Remove ${person.name}`"
            :disabled="busy"
            @click="remove(person.user_id)"
          >
            <X aria-hidden="true" /> Remove
          </button>
        </li>
      </ul>
      <p v-else class="mg-members-empty">
        No authorized users yet. Add users below to delegate filtering.
      </p>
    </div>
    <div v-if="group.capabilities.administer" class="mg-members-add">
      <div class="mg-members-picker">
        <label :for="`${id}-input`">Add users</label>
        <div ref="field" class="mg-member-search">
          <Search aria-hidden="true" />
          <input
            :id="`${id}-input`"
            ref="input"
            v-model="query"
            role="combobox"
            type="text"
            placeholder="Search users by name or email"
            autocomplete="off"
            aria-autocomplete="list"
            :aria-expanded="open"
            :aria-controls="`${id}-list`"
            :aria-activedescendant="active >= 0 ? `${id}-option-${active}` : undefined"
            :disabled="busy"
            @focus="show"
            @click="show"
            @input="search"
            @keydown="keydown"
          />
          <button
            type="button"
            :aria-label="open ? 'Hide user choices' : 'Show user choices'"
            :disabled="busy"
            @mousedown.prevent
            @click="togglePicker"
          >
            <ChevronUp v-if="open" aria-hidden="true" /><ChevronDown v-else aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
    <footer v-if="group.capabilities.administer" class="mg-members-footer">
      <small v-if="changed" role="status">Save to apply your membership changes.</small>
      <button
        class="button button-primary save-button"
        type="button"
        :disabled="busy || !changed"
        @click="
          close();
          emit('save');
        "
      >
        Save authorized users
      </button>
    </footer>
    <Teleport to="body">
      <div
        v-if="open"
        ref="panel"
        class="mg-member-options marketplace-app--workspace"
        popover="manual"
      >
        <RetryNotice
          v-if="error"
          message="Users could not be loaded. Your search is kept."
          :pending="loading"
          :disabled="busy"
          @retry="lookup.retry"
        />
        <p v-else-if="loading" role="status">Searching users…</p>
        <div :id="`${id}-list`" role="listbox" aria-label="Available users" :aria-busy="loading">
          <template v-if="!loading && !error">
            <p v-if="!candidates.length" role="status">
              No users available. Try another name or email.
            </p>
            <button
              v-for="(person, index) in candidates"
              :id="`${id}-option-${index}`"
              :key="person.user_id"
              type="button"
              role="option"
              :aria-label="`Add ${person.name}`"
              :aria-selected="active === index"
              :aria-describedby="`${id}-context-${person.user_id}`"
              :disabled="busy || modelValue.length >= 200"
              class="mg-member-option"
              :class="{ 'is-active': active === index }"
              @pointerenter="active = index"
              @mousedown.prevent
              @click="add(person)"
            >
              <InitialsAvatar :name="person.name" />
              <span class="mg-member-option-copy"
                ><strong>{{ person.name }}</strong
                ><small :id="`${id}-context-${person.user_id}`">{{ context(person) }}</small></span
              ><span class="mg-member-add-action">Add</span>
            </button>
          </template>
        </div>
        <p v-if="!loading && (lookup.result.value?.total ?? 0) > 20" class="mg-member-limit">
          Showing the first 20 matches. Refine your search to find someone else.
        </p>
      </div>
    </Teleport>
  </section>
</template>
<style scoped>
.mg-members {
  display: grid;
  gap: var(--space-5);
}
.mg-members-current {
  display: grid;
  gap: var(--space-3);
}
.mg-members h4 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.mg-members-list {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.mg-members-row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-2) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  flex-wrap: wrap;
}
.mg-members-row strong {
  font-size: var(--font-size-small);
}
.mg-member-domains {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.mg-member-domains :deep(.marketplace-status-badge) {
  white-space: normal;
}
.mg-member-domains small,
.mg-members-empty {
  color: var(--fg-secondary);
}
.mg-member-remove {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-6);
  margin-inline-start: auto;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--status-danger);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.mg-member-remove svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.mg-members-add {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: var(--space-4);
}
.mg-members-picker {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.mg-members-picker label {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.mg-member-search {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
  padding-inline: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}
/* Match neighboring inputs with one calm border; focus remains visible without stacked outlines. */
.mg-member-search:hover {
  border-color: var(--border-hover);
}
.mg-member-search:focus-within {
  border-color: var(--focus-ring);
}
.mg-member-search svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.mg-members .mg-member-search input {
  flex: 1;
  min-width: 0;
  min-height: calc(var(--form-select-height) - var(--border-width) * 2);
  padding: 0;
  border: 0;
  background: transparent;
}
.mg-members .mg-member-search input:focus-visible {
  outline: none;
}
.mg-member-search button {
  display: inline-flex;
  min-height: var(--space-5);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.mg-members-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
}
.mg-member-options {
  position: fixed;
  inset: auto;
  z-index: var(--breadcrumb-menu-layer);
  box-sizing: border-box;
  overflow: auto;
  scrollbar-gutter: stable;
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--navigation-panel-shadow);
  font-size: var(--font-size-small);
}
.mg-member-options p {
  margin: 0;
  padding: var(--space-3);
}
.mg-member-option {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-2);
  border: 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
  border-radius: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: start;
  cursor: pointer;
}
.mg-member-option:last-child {
  border-bottom: 0;
}
.mg-member-option:is(:hover, .is-active) {
  background: var(--bg-hover);
}
.mg-member-option-copy {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.mg-member-option-copy small,
.mg-member-limit {
  color: var(--fg-secondary);
}
.mg-member-add-action {
  margin-inline-start: auto;
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.mg-member-options :deep(.owner-avatar),
.mg-members-row :deep(.owner-avatar) {
  background: var(--bg-hover);
}
@media (max-width: 760px) {
  .mg-members-add {
    grid-template-columns: minmax(0, 1fr);
  }
  .mg-members-row {
    gap: var(--space-2);
  }
  .mg-member-domains {
    flex: 1;
  }
}
</style>
