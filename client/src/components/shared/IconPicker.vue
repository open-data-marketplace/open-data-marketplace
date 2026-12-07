<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { Check, X } from '@lucide/vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import type { EntityIconOption } from './entityIcons';

const props = defineProps<{
  open: boolean;
  selected: string;
  icons: readonly EntityIconOption[];
  title: string;
  searchPlaceholder?: string;
}>();
const emit = defineEmits<{
  'update:open': [open: boolean];
  'update:selected': [key: string];
  confirm: [];
  cancel: [];
}>();
const dialog = ref<HTMLDialogElement | null>(null);
const searchInput = ref<HTMLInputElement | null>(null);
const iconButtons = ref<HTMLButtonElement[]>([]);
const query = ref('');

const filteredIcons = () => {
  const search = query.value.trim().toLocaleLowerCase();
  return search
    ? props.icons.filter((option) =>
        `${option.label} ${option.key} ${option.keywords.join(' ')}`
          .toLocaleLowerCase()
          .includes(search),
      )
    : props.icons;
};

function closePicker() {
  emit('cancel');
  emit('update:open', false);
}

function navigateIcons(event: KeyboardEvent) {
  const direction =
    event.key === 'ArrowRight' || event.key === 'ArrowDown'
      ? 1
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
        ? -1
        : 0;
  const currentIndex = iconButtons.value.indexOf(document.activeElement as HTMLButtonElement);
  if (!direction || currentIndex < 0 || !iconButtons.value.length) return;
  event.preventDefault();
  const nextIndex =
    (currentIndex + direction + iconButtons.value.length) % iconButtons.value.length;
  iconButtons.value[nextIndex]?.focus();
}

async function syncDialog(open: boolean) {
  const element = dialog.value;
  if (!element) return;
  if (open) {
    if (!element.open) {
      if (typeof element.showModal === 'function') element.showModal();
      else element.setAttribute('open', '');
    }
    await nextTick();
    searchInput.value?.focus();
  } else if (element.open) {
    if (typeof element.close === 'function') element.close();
    else element.removeAttribute('open');
  }
}

watch(() => props.open, syncDialog, { immediate: true, flush: 'post' });
onBeforeUnmount(() => {
  if (!dialog.value?.open) return;
  if (typeof dialog.value.close === 'function') dialog.value.close();
  else dialog.value.removeAttribute('open');
});
</script>

<template>
  <dialog
    ref="dialog"
    class="icon-picker"
    aria-labelledby="icon-picker-title"
    @cancel.prevent="closePicker"
  >
    <header class="icon-picker__header">
      <h2 id="icon-picker-title">{{ title }}</h2>
      <button
        class="icon-picker__close"
        type="button"
        aria-label="Close icon picker"
        @click="closePicker"
      >
        <X aria-hidden="true" />
      </button>
      <label class="sr-only" for="icon-picker-search">Search icons</label>
      <input
        id="icon-picker-search"
        ref="searchInput"
        v-model="query"
        class="icon-picker__search"
        type="search"
        :placeholder="searchPlaceholder ?? 'Search icons...'"
      />
    </header>
    <div class="icon-picker__grid" role="group" :aria-label="title" @keydown="navigateIcons">
      <button
        v-for="option in filteredIcons()"
        :key="option.key"
        ref="iconButtons"
        class="icon-picker__item"
        :class="{ 'icon-picker__item--selected': selected === option.key }"
        type="button"
        :aria-label="option.label"
        :aria-pressed="selected === option.key"
        @click="emit('update:selected', option.key)"
      >
        <span class="icon-picker__icon">
          <MarketplaceIcon v-if="typeof option.icon === 'string'" :name="option.icon" />
          <component :is="option.icon" v-else aria-hidden="true" />
          <Check v-if="selected === option.key" class="icon-picker__check" aria-hidden="true" />
        </span>
        <span class="icon-picker__label">{{ option.label }}</span>
      </button>
      <p v-if="!filteredIcons().length" class="icon-picker__empty" role="status">
        No icons match your search.
      </p>
    </div>
    <footer class="icon-picker__actions">
      <button class="secondary-button" type="button" @click="closePicker">Cancel</button>
      <button class="save-button" type="button" @click="emit('confirm')">Select icon</button>
    </footer>
  </dialog>
</template>

<style scoped>
.icon-picker {
  box-sizing: border-box;
  width: min(640px, calc(100vw - 32px));
  max-width: 640px;
  max-height: min(780px, calc(100dvh - 32px));
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.icon-picker__header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 44px;
  align-items: center;
  gap: var(--space-3);
}
.icon-picker__header h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
}
.icon-picker__close {
  display: grid;
  width: 44px;
  height: 44px;
  place-items: center;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.icon-picker__close:hover {
  background: var(--bg-subtle);
  color: var(--link-hover);
}
.icon-picker__close > :deep(svg) {
  width: 20px;
  height: 20px;
}
.icon-picker__search {
  box-sizing: border-box;
  width: 100%;
  min-height: var(--form-control-height);
  grid-column: 1 / -1;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.icon-picker__grid {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: var(--space-3) var(--space-2);
  max-height: min(440px, 52dvh);
  overflow-y: auto;
  padding-block: var(--space-4);
}
.icon-picker__item {
  display: grid;
  min-width: 0;
  justify-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.icon-picker__icon {
  position: relative;
  display: inline-grid;
  width: 56px;
  height: 56px;
  place-items: center;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--link-color);
  transition:
    background var(--motion),
    border-color var(--motion);
}
.icon-picker__icon > :deep(svg) {
  width: 24px;
  height: 24px;
}
.icon-picker__icon > :deep(.icon) {
  width: 24px;
  height: 24px;
}
.icon-picker__item:hover .icon-picker__icon {
  background: var(--bg-subtle);
}
.icon-picker__item:focus-visible {
  outline: var(--focus-width) solid var(--link-color);
  outline-offset: var(--focus-offset);
  border-radius: var(--radius-sm);
}
.icon-picker__item--selected .icon-picker__icon {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.icon-picker__check {
  position: absolute;
  right: 2px;
  bottom: 2px;
  width: 14px;
  height: 14px;
  padding: 2px;
  border-radius: var(--radius-pill);
  background: var(--action-bg);
  color: var(--action-text);
}
.icon-picker__label {
  max-width: 100%;
  overflow: hidden;
  font-size: var(--font-size-badge);
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.icon-picker__empty {
  grid-column: 1 / -1;
  margin: var(--space-4) 0;
  color: var(--fg-secondary);
  text-align: center;
}
.icon-picker__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
  border: 0;
}

@media (max-width: 900px) {
  .icon-picker__grid {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
}

@media (max-width: 700px) {
  .icon-picker {
    padding: var(--space-4);
  }
  .icon-picker__grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}
</style>
