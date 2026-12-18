<script setup lang="ts" generic="Value extends string | number | null">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  useSlots,
  watch,
} from 'vue';
import type { Component } from 'vue';
import { useRetryableSearch } from '../../composables/useRetryableSearch';
import MarketplaceIcon from './MarketplaceIcon.vue';
import EntityIcon from './EntityIcon.vue';
import type { EntityIdentity } from './entityVisuals';
import { lazyComponent } from './lazyComponent';

export type AppSelectValue = string | number | null;

export interface AppSelectOption<OptionValue extends AppSelectValue = AppSelectValue> {
  value: OptionValue;
  label: string;
  parentValue?: OptionValue;
  description?: string;
  icon?: string | Component;
  entityType?: EntityIdentity;
  avatarName?: string;
  disabled?: boolean;
  group?: string;
  badge?: string;
}

const props = withDefaults(
  defineProps<{
    id: string;
    label: string;
    modelValue: Value;
    options: AppSelectOption<Value>[];
    pinnedOptions?: AppSelectOption<Value>[];
    emptyText?: string;
    menuMaxHeight?: number;
    menuWidth?: 'trigger' | 'content';
    placeholder?: string;
    searchPlaceholder?: string;
    searchable?: boolean;
    mode?: 'flat' | 'tree';
    showSelectedBadge?: boolean;
    wrapLabels?: boolean;
    required?: boolean;
    disabled?: boolean;
    error?: string;
    helperText?: string;
    helperRole?: 'status';
    size?: 'default' | 'compact';
    labelHidden?: boolean;
    remoteSearch?: (query: string, signal?: AbortSignal) => Promise<AppSelectOption<Value>[]>;
  }>(),
  {
    pinnedOptions: () => [],
    menuMaxHeight: 320,
    menuWidth: 'trigger',
    placeholder: 'Select an option',
    searchPlaceholder: 'Search options...',
    searchable: false,
    mode: 'flat',
    required: false,
    disabled: false,
    error: '',
    helperText: '',
    size: 'default',
    labelHidden: false,
  },
);

const AppSelectTree = lazyComponent(() => import('./AppSelectTree.vue'));
const RetryNotice = lazyComponent(() => import('./RetryNotice.vue'));
const InitialsAvatar = lazyComponent(() => import('./InitialsAvatar.vue'));
const emit = defineEmits<{ 'update:modelValue': [value: Value] }>();
const root = ref<HTMLElement | null>(null);
const teleportTarget = computed(() => root.value?.closest('dialog') ?? 'body');
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLDivElement | null>(null);
const searchInput = ref<HTMLInputElement | null>(null);
const isOpen = ref(false);
const searchText = ref('');
// Optional result pagination stays inside the accessible picker without changing existing selects.
const slots = useSlots();
const lookup = useRetryableSearch(
  async (query: string, signal) => (await props.remoteSearch?.(query, signal)) ?? [],
);
const remoteOptions = computed(() => lookup.result.value ?? []);
const chosenOption = shallowRef<AppSelectOption<Value>>();
const { loading: remoteLoading, error: remoteError, retrying: remoteRetrying } = lookup;
const activeIndex = ref(-1);
let typeahead = '';
let typeaheadTimer: ReturnType<typeof setTimeout> | undefined;
let resizeObserver: ResizeObserver | undefined;

const VIEWPORT_PADDING = 12;
const GAP = 6;

const listboxId = computed(() => `${props.id}-listbox`);
const helperId = computed(() => `${props.id}-helper`);
const errorId = computed(() => `${props.id}-error`);
const describedBy = computed(
  () =>
    [props.helperText && helperId.value, props.error && errorId.value].filter(Boolean).join(' ') ||
    undefined,
);
const selectedOption = computed(
  () =>
    // A remote choice has a real name even when initial options contain only an ID placeholder.
    (props.remoteSearch && chosenOption.value?.value === props.modelValue
      ? chosenOption.value
      : undefined) ??
    props.options.find((option) => option.value === props.modelValue) ??
    remoteOptions.value.find((option) => option.value === props.modelValue),
);
const filteredOptions = computed(() => {
  const query = searchText.value.trim().toLocaleLowerCase();
  // Pinned routing choices remain available while a remote person search loads or fails.
  return [...props.pinnedOptions, ...(props.remoteSearch ? remoteOptions.value : props.options)]
    .map((option, originalIndex) => ({ option, originalIndex }))
    .filter(
      ({ option }) =>
        props.pinnedOptions.includes(option) ||
        props.remoteSearch ||
        !query ||
        `${option.label} ${option.description ?? ''}`.toLocaleLowerCase().includes(query),
    );
});

function optionId(index: number) {
  return `${listboxId.value}-option-${index}`;
}

function positionMenu() {
  const triggerRect = trigger.value?.getBoundingClientRect();
  const menu = panel.value;
  if (!triggerRect || !menu) return;

  // Long search-scope names can use a wider panel without enlarging the search control.
  const contentWidth = props.menuWidth === 'content';
  menu.style.width = contentWidth ? 'max-content' : `${triggerRect.width}px`;
  menu.style.minWidth = contentWidth
    ? `${Math.min(triggerRect.width, window.innerWidth - VIEWPORT_PADDING * 2)}px`
    : '';
  menu.style.maxHeight = 'none';
  const preferredHeight = Math.min(props.menuMaxHeight, menu.scrollHeight);
  // Keep a portalled picker inside the dialog body so its footer remains reachable.
  const dialog = root.value?.closest('dialog');
  const heading = dialog?.querySelector('.tag-dialog__heading')?.getBoundingClientRect();
  const footer = dialog?.querySelector('.tag-dialog__footer')?.getBoundingClientRect();
  const lowerBoundary = Math.min(window.innerHeight, footer?.top ?? window.innerHeight);
  const upperBoundary = Math.max(0, heading?.bottom ?? 0);
  const spaceBelow = lowerBoundary - triggerRect.bottom - VIEWPORT_PADDING;
  const spaceAbove = triggerRect.top - upperBoundary - VIEWPORT_PADDING;
  const openUp = spaceBelow < preferredHeight + GAP && spaceAbove > spaceBelow;
  const availableHeight = Math.max(
    0,
    Math.min(props.menuMaxHeight, (openUp ? spaceAbove : spaceBelow) - GAP),
  );

  menu.style.maxHeight = `${availableHeight}px`;
  const menuHeight = menu.getBoundingClientRect().height;
  menu.style.top = `${openUp ? triggerRect.top - menuHeight - GAP : triggerRect.bottom + GAP}px`;
  menu.style.left = `${
    props.mode === 'tree' || contentWidth
      ? Math.max(
          VIEWPORT_PADDING,
          Math.min(triggerRect.left, window.innerWidth - menu.offsetWidth - VIEWPORT_PADDING),
        )
      : triggerRect.left
  }px`;
}

function firstEnabledIndex(options = filteredOptions.value) {
  return options.findIndex(({ option }) => !option.disabled);
}

function openMenu() {
  if (props.disabled) return;
  if (!props.remoteSearch) searchText.value = '';
  const selectedIndex = filteredOptions.value.findIndex(
    ({ option }) => option.value === props.modelValue && !option.disabled,
  );
  activeIndex.value = selectedIndex >= 0 ? selectedIndex : firstEnabledIndex();
  isOpen.value = true;
  if (props.remoteSearch && !remoteError.value) loadRemoteOptions(searchText.value);
  void nextTick(() => {
    positionMenu();
    if (panel.value && trigger.value && typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(positionMenu);
      resizeObserver.observe(trigger.value);
      resizeObserver.observe(panel.value);
    }
    if (props.searchable) searchInput.value?.focus();
  });
}

function closeMenu(restoreFocus = false) {
  // Closing or leaving the page invalidates late directory-search responses.
  lookup.cancel();
  isOpen.value = false;
  resizeObserver?.disconnect();
  resizeObserver = undefined;
  if (!props.remoteSearch) searchText.value = '';
  activeIndex.value = -1;
  if (restoreFocus) void nextTick(() => trigger.value?.focus());
}

function moveActive(direction: 1 | -1) {
  const options = filteredOptions.value;
  if (!options.length) return;
  let index = activeIndex.value;
  for (let attempt = 0; attempt < options.length; attempt += 1) {
    index = (index + direction + options.length) % options.length;
    if (!options[index].option.disabled) {
      activeIndex.value = index;
      void nextTick(() =>
        document.getElementById(optionId(index))?.scrollIntoView?.({ block: 'nearest' }),
      );
      return;
    }
  }
}

function setActiveBoundary(boundary: 'first' | 'last') {
  const options = filteredOptions.value;
  const indices = options
    .map(({ option }, index) => (option.disabled ? -1 : index))
    .filter((index) => index >= 0);
  if (!indices.length) return;
  activeIndex.value = boundary === 'first' ? indices[0] : indices[indices.length - 1];
}

function selectOption(option: AppSelectOption<Value>) {
  if (option.disabled || props.disabled) return;
  chosenOption.value = option;
  emit('update:modelValue', option.value);
  closeMenu(true);
  searchText.value = '';
}

function selectActiveOption() {
  const active = filteredOptions.value[activeIndex.value]?.option;
  if (active) selectOption(active);
}

function handleTriggerKeydown(event: KeyboardEvent) {
  if (props.mode === 'tree' && isOpen.value && event.key !== 'Escape') return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (!isOpen.value) openMenu();
    else moveActive(event.key === 'ArrowDown' ? 1 : -1);
  } else if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    if (isOpen.value) selectActiveOption();
    else openMenu();
  } else if (event.key === 'Escape' && isOpen.value) {
    event.preventDefault();
    closeMenu(true);
  } else if (event.key === 'Home' && isOpen.value) {
    event.preventDefault();
    setActiveBoundary('first');
  } else if (event.key === 'End' && isOpen.value) {
    event.preventDefault();
    setActiveBoundary('last');
  } else if (!props.searchable && event.key.length === 1 && !event.ctrlKey && !event.metaKey) {
    typeahead += event.key.toLocaleLowerCase();
    if (typeaheadTimer) clearTimeout(typeaheadTimer);
    typeaheadTimer = setTimeout(() => {
      typeahead = '';
    }, 700);
    const match = props.options.findIndex(
      (option) => !option.disabled && option.label.toLocaleLowerCase().startsWith(typeahead),
    );
    if (match >= 0) {
      const selected = props.options[match];
      emit('update:modelValue', selected.value);
    }
  }
}

function handleMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Tab' && (remoteError.value || remoteRetrying.value || slots.footer)) return;
  // Retry is an ordinary button, not a listbox option; Enter/Space must activate it normally.
  if ((event.target as Element).closest('.retry-notice, .app-select__footer')) {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeMenu(true);
    }
    return;
  }
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    moveActive(event.key === 'ArrowDown' ? 1 : -1);
  } else if (event.key === 'Home') {
    event.preventDefault();
    setActiveBoundary('first');
  } else if (event.key === 'End') {
    event.preventDefault();
    setActiveBoundary('last');
  } else if (event.key === 'Enter') {
    event.preventDefault();
    selectActiveOption();
  } else if (event.key === 'Escape') {
    event.preventDefault();
    closeMenu(true);
  } else if (event.key === 'Tab') {
    closeMenu();
  }
}

function handleMenuFocusOut(event: FocusEvent) {
  // Native scrollbar clicks transfer focus to the enclosing dialog without leaving the picker.
  const target = event.relatedTarget;
  if (target instanceof HTMLDialogElement && target === panel.value?.closest('dialog')) {
    // Keep Escape and keyboard navigation with the picker after a native scrollbar gesture.
    void nextTick(() => (searchInput.value ?? trigger.value)?.focus({ preventScroll: true }));
    return;
  }
  if (
    !(target instanceof Node) ||
    (!root.value?.contains(target) && !panel.value?.contains(target))
  )
    closeMenu();
}
function handleOutsidePointer(event: PointerEvent) {
  const target = event.target as Node;
  if (root.value?.contains(target) || panel.value?.contains(target)) return;
  closeMenu();
}

function handleWindowChange(event: Event) {
  // Scrolling results must preserve the chosen position; only movement outside the menu moves its anchor.
  if (
    event.type === 'scroll' &&
    event.target instanceof Node &&
    panel.value?.contains(event.target)
  )
    return;
  if (isOpen.value) positionMenu();
}

function loadRemoteOptions(query: string) {
  // Initial opening uses the same bounded, abortable request lifecycle as a manual retry.
  activeIndex.value = -1;
  lookup.run(query);
}
function refreshRemoteOptions() {
  // Page changes reuse the current query and cancel superseded reads through the shared lookup.
  if (props.disabled || remoteLoading.value) return;
  loadRemoteOptions(searchText.value);
  void nextTick(() => searchInput.value?.focus());
}
function retryRemoteOptions() {
  // Retry keeps the entered query and returns keyboard focus to its search field.
  if (props.disabled) return;
  lookup.retry();
  void nextTick(() => searchInput.value?.focus());
}
watch(
  searchText,
  (query) => {
    // Synchronous invalidation prevents a stale result appearing during the typing delay.
    if (!isOpen.value || !props.remoteSearch) return;
    activeIndex.value = -1;
    lookup.run(query, 200);
  },
  { flush: 'sync' },
);

watch(filteredOptions, (options) => {
  if (!isOpen.value) return;
  activeIndex.value = firstEnabledIndex(options);
  void nextTick(positionMenu);
});

onMounted(() => {
  document.addEventListener('pointerdown', handleOutsidePointer);
  window.addEventListener('resize', handleWindowChange);
  window.addEventListener('scroll', handleWindowChange, true);
  window.visualViewport?.addEventListener('resize', handleWindowChange);
  window.visualViewport?.addEventListener('scroll', handleWindowChange);
});

onBeforeUnmount(() => {
  lookup.cancel();
  document.removeEventListener('pointerdown', handleOutsidePointer);
  window.removeEventListener('resize', handleWindowChange);
  window.removeEventListener('scroll', handleWindowChange, true);
  window.visualViewport?.removeEventListener('resize', handleWindowChange);
  window.visualViewport?.removeEventListener('scroll', handleWindowChange);
  resizeObserver?.disconnect();
  if (typeaheadTimer) clearTimeout(typeaheadTimer);
});
</script>

<template>
  <div
    ref="root"
    class="app-select"
    :class="[
      `app-select--${size}`,
      { 'app-select--open': isOpen, 'app-select--disabled': disabled, 'app-select--error': error },
    ]"
  >
    <label
      class="app-select__label"
      :class="{ 'app-select__label--hidden': labelHidden }"
      :for="id"
    >
      {{ label }}<span v-if="required" aria-hidden="true"> *</span>
    </label>
    <button
      :id="id"
      ref="trigger"
      class="app-select__trigger marketplace-filter-control"
      type="button"
      role="combobox"
      :aria-label="label"
      :aria-haspopup="mode === 'tree' ? 'dialog' : 'listbox'"
      :aria-expanded="isOpen"
      :aria-controls="listboxId"
      :aria-activedescendant="
        mode === 'flat' && isOpen && !searchable && activeIndex >= 0
          ? optionId(activeIndex)
          : undefined
      "
      :aria-required="required"
      :aria-invalid="error ? 'true' : undefined"
      :aria-describedby="describedBy"
      :disabled="disabled"
      @click="isOpen ? closeMenu() : openMenu()"
      @keydown="handleTriggerKeydown"
    >
      <template v-if="selectedOption">
        <InitialsAvatar
          v-if="selectedOption.avatarName"
          :name="selectedOption.avatarName"
          size="small"
        />
        <EntityIcon
          v-else-if="selectedOption.entityType"
          :entity-type="selectedOption.entityType"
          size="sm"
        /><MarketplaceIcon
          v-else-if="typeof selectedOption.icon === 'string'"
          :name="selectedOption.icon"
        />
        <component
          v-else-if="selectedOption.icon"
          :is="selectedOption.icon"
          class="app-select__icon"
          aria-hidden="true"
        />
        <span class="app-select__value" :class="{ 'app-select__label--wrap': wrapLabels }">{{
          selectedOption.label
        }}</span>
        <!-- Optional scope labels distinguish the selected physical Asset kind without changing other selectors. -->
        <small v-if="showSelectedBadge && selectedOption.badge" class="app-select__badge">{{
          selectedOption.badge
        }}</small>
      </template>
      <span v-else class="app-select__value app-select__value--placeholder">{{ placeholder }}</span>
      <MarketplaceIcon class="app-select__chevron" name="chevron" />
    </button>

    <p v-if="helperText && !error" :id="helperId" class="app-select__helper" :role="helperRole">
      {{ helperText }}
    </p>
    <p v-if="error" :id="errorId" class="app-select__error" role="alert">{{ error }}</p>

    <Teleport :to="teleportTarget">
      <div
        v-if="isOpen"
        :id="mode === 'tree' ? listboxId : undefined"
        ref="panel"
        class="app-select__menu"
        :class="{ 'app-select__menu--content': menuWidth === 'content' }"
        :role="mode === 'tree' ? 'dialog' : undefined"
        :aria-label="mode === 'tree' ? label : undefined"
        @keydown="handleMenuKeydown"
        @focusout="handleMenuFocusOut"
      >
        <div v-if="mode === 'flat' && searchable" class="app-select__search">
          <MarketplaceIcon name="search" />
          <input
            :id="`${id}-search`"
            ref="searchInput"
            v-model="searchText"
            type="search"
            role="searchbox"
            :aria-label="searchPlaceholder"
            :placeholder="searchPlaceholder"
            autocomplete="off"
            :aria-controls="listboxId"
            :aria-expanded="mode === 'flat' ? isOpen : undefined"
            :aria-activedescendant="
              mode === 'flat' && activeIndex >= 0 ? optionId(activeIndex) : undefined
            "
          />
        </div>
        <RetryNotice
          v-if="remoteError || remoteRetrying"
          message="Options could not be loaded. Your search is kept."
          :pending="remoteLoading"
          :disabled="disabled"
          @retry="retryRemoteOptions"
        />
        <AppSelectTree
          v-if="mode === 'tree'"
          :id="id"
          :label="label"
          :options="options"
          :model-value="modelValue"
          :search-placeholder="searchPlaceholder"
          @select="selectOption"
          @close="closeMenu(true)"
        />
        <div
          v-else
          :id="listboxId"
          class="app-select__options"
          role="listbox"
          :aria-label="label"
          :aria-activedescendant="
            !searchable && activeIndex >= 0 ? optionId(activeIndex) : undefined
          "
        >
          <div
            v-if="
              !remoteError &&
              !remoteRetrying &&
              (remoteLoading || !filteredOptions.length || (emptyText && !remoteOptions.length))
            "
            class="app-select__empty"
            role="status"
          >
            {{ remoteLoading ? 'Searching…' : (emptyText ?? 'No options found') }}
          </div>
          <template
            v-for="({ option }, index) in filteredOptions"
            :key="`${typeof option.value}:${String(option.value)}:${index}`"
          >
            <div
              v-if="option.group && option.group !== filteredOptions[index - 1]?.option.group"
              class="app-select__group"
              role="presentation"
            >
              {{ option.group }}
            </div>
            <button
              :id="optionId(index)"
              class="app-select__option"
              :class="{
                'app-select__option--selected': option.value === modelValue,
                'app-select__option--active': index === activeIndex,
              }"
              type="button"
              role="option"
              :aria-selected="option.value === modelValue"
              :disabled="option.disabled"
              @mouseenter="activeIndex = index"
              @mousedown.prevent
              @click="selectOption(option)"
            >
              <InitialsAvatar v-if="option.avatarName" :name="option.avatarName" size="small" />
              <EntityIcon
                v-else-if="option.entityType"
                :entity-type="option.entityType"
                size="sm"
              /><MarketplaceIcon v-else-if="typeof option.icon === 'string'" :name="option.icon" />
              <component
                v-else-if="option.icon"
                :is="option.icon"
                class="app-select__icon"
                aria-hidden="true"
              />
              <span
                class="app-select__option-copy"
                :class="{ 'app-select__option-copy--context': !!option.group }"
              >
                <span
                  class="app-select__option-label"
                  :class="{ 'app-select__label--wrap': wrapLabels }"
                  >{{ option.label }}</span
                >
                <span v-if="option.description" class="app-select__option-description">{{
                  option.description
                }}</span>
              </span>
              <small v-if="option.badge" class="app-select__badge">{{ option.badge }}</small>
              <MarketplaceIcon
                v-if="option.value === modelValue"
                class="app-select__check"
                name="check"
              />
            </button>
          </template>
        </div>
        <div v-if="$slots.footer" class="app-select__footer">
          <slot name="footer" :refresh="refreshRemoteOptions" :pending="remoteLoading" />
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.app-select {
  position: relative;
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.marketplace-filter-panel .app-select {
  width: 100%;
}
.app-select__label {
  color: var(--filter-label-color, var(--fg-primary));
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.app-select__label--hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.app-select__trigger {
  display: flex;
  width: 100%;
  min-width: 0;
  min-height: var(--form-select-height);
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--motion),
    background-color var(--motion),
    box-shadow var(--motion);
}
.app-select--compact .app-select__trigger {
  min-height: 36px;
  font-size: var(--font-size-small);
}
.app-select__trigger:hover:not(:disabled) {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}
.app-select__trigger:focus-visible,
.app-select--open .app-select__trigger {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  border-color: var(--focus-ring);
}
.app-select__value {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--fg-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.app-select__value--placeholder {
  color: var(--fg-secondary);
}
.marketplace-filter-panel .app-select__value {
  color: inherit;
}
.app-select__trigger :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 var(--icon-size-control);
}
.app-select__trigger > .app-select__icon {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 var(--icon-size-control);
  color: var(--link-color);
}
.app-select__trigger :deep(.avatar) {
  flex: 0 0 auto;
}
.app-select__chevron {
  margin-left: auto;
  color: var(--fg-secondary);
  transition: transform var(--motion);
}
.app-select--open .app-select__chevron {
  transform: rotate(180deg);
}
.app-select--disabled .app-select__trigger {
  border-color: var(--border-default);
  background: var(--bg-canvas);
  color: var(--fg-muted);
  cursor: not-allowed;
}
.app-select__helper,
.app-select__error {
  margin: 0;
  font-size: var(--font-size-caption);
}
.app-select__helper {
  color: var(--fg-secondary);
}
.app-select__error {
  color: var(--status-danger);
}
.app-select--error .app-select__trigger {
  border-color: var(--status-danger);
}
.app-select--error .app-select__trigger:focus-visible,
.app-select--error.app-select--open .app-select__trigger {
  outline-color: var(--status-danger);
  border-color: var(--status-danger);
}
.app-select__menu {
  position: fixed;
  z-index: 1000;
  display: flex;
  flex-direction: column;
  padding: var(--space-1);
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.app-select__menu--content,
.app-select__menu[role='dialog'] {
  max-width: calc(100vw - var(--space-6));
}
.app-select__menu[role='dialog'] {
  min-width: min(var(--layout-sidebar-filter), calc(100vw - var(--space-6)));
}
.app-select__search {
  display: flex;
  min-height: 40px;
  flex: 0 0 40px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  color: var(--fg-secondary);
}
.app-select__search :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: 0 0 var(--icon-size-small);
}
.app-select__search input {
  width: 100%;
  min-width: 0;
  height: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.app-select__footer {
  flex: 0 0 auto;
}
.app-select__options {
  display: grid;
  gap: var(--space-1);
  min-height: 0;
  overflow-y: auto;
  padding-block: var(--space-1);
}
.app-select__option {
  display: flex;
  width: 100%;
  min-height: 42px;
  align-items: center;
  gap: var(--space-3);
  padding: 9px var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.app-select__option :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 var(--icon-size-control);
  color: var(--link-color);
}
.app-select__option > .app-select__icon {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 var(--icon-size-control);
  color: var(--link-color);
}
.app-select__option:hover:not(:disabled),
.app-select__option--active:not(:disabled),
.app-select__option--selected:not(:disabled) {
  background: var(--bg-subtle);
}
.app-select__option:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.app-select__option-copy {
  display: grid;
  min-width: 0;
  flex: 1;
  gap: 2px;
}
.app-select__option-label {
  overflow: hidden;
  font-size: var(--font-size-small);
  font-weight: 550;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Keep identifiers readable when a labelled choice needs more than one line. */
.app-select__label--wrap {
  white-space: normal;
  overflow-wrap: anywhere;
}
.app-select__option-description {
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.app-select__option-copy--context .app-select__option-description {
  white-space: normal;
  overflow-wrap: anywhere;
}
.app-select__check {
  margin-left: auto;
  color: var(--link-color);
}
.app-select__group {
  padding: var(--space-2) var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.app-select__badge {
  display: inline-flex;
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.app-select__empty {
  padding: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>
