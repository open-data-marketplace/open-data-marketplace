<script setup lang="ts">
import { CalendarDays, ChevronLeft, ChevronRight } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';

const props = defineProps<{ id: string; label: string; modelValue: string }>();
const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const open = ref(false);
const month = ref(new Date());
const weekdays = Array.from({ length: 7 }, (_, index) =>
  new Intl.DateTimeFormat(undefined, { weekday: 'short' }).format(new Date(2024, 0, index + 1)),
);

function dateFromIso(value: string): Date | null {
  // Calendar dates stay local so the selected day does not shift with a timezone offset.
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const [year, monthNumber, day] = value.split('-').map(Number);
  const date = new Date(year, monthNumber - 1, day);
  return date.getFullYear() === year &&
    date.getMonth() === monthNumber - 1 &&
    date.getDate() === day
    ? date
    : null;
}

function iso(date: Date): string {
  // Persist the chosen calendar day in the API's date-only format.
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

const displayDate = computed(() => {
  const date = dateFromIso(props.modelValue);
  return date
    ? new Intl.DateTimeFormat(undefined, {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      }).format(date)
    : 'Select date';
});
const monthLabel = computed(() =>
  new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' }).format(month.value),
);
const days = computed(() => {
  // Monday-first weeks match the calendar convention used by the marketplace's Dutch locale.
  const year = month.value.getFullYear();
  const monthNumber = month.value.getMonth();
  const offset = (new Date(year, monthNumber, 1).getDay() + 6) % 7;
  const count = new Date(year, monthNumber + 1, 0).getDate();
  return [
    ...Array.from({ length: offset }, () => ''),
    ...Array.from({ length: count }, (_, index) => iso(new Date(year, monthNumber, index + 1))),
  ];
});

function positionPanel(): void {
  // Keep the calendar beside its field, opening upward when the page edge is near.
  if (!trigger.value || !panel.value) return;
  const rect = trigger.value.getBoundingClientRect();
  const width = panel.value.getBoundingClientRect().width;
  const height = panel.value.getBoundingClientRect().height;
  const gap = 8;
  const edge = 12;
  panel.value.style.left = `${Math.max(edge, Math.min(rect.left, window.innerWidth - width - edge))}px`;
  panel.value.style.top = `${
    window.innerHeight - rect.bottom < height + gap + edge && rect.top > height + gap
      ? rect.top - height - gap
      : rect.bottom + gap
  }px`;
}

async function show(): Promise<void> {
  // Open the chosen month, or today's month when no date has been set.
  const selected = dateFromIso(props.modelValue) ?? new Date();
  month.value = new Date(selected.getFullYear(), selected.getMonth(), 1);
  open.value = true;
  await nextTick();
  positionPanel();
  const focusDate = props.modelValue || iso(new Date());
  (
    panel.value?.querySelector<HTMLButtonElement>(`[data-date="${focusDate}"]`) ??
    panel.value?.querySelector<HTMLButtonElement>('[data-date]')
  )?.focus();
}

function close(restoreFocus = false): void {
  // Returning focus lets keyboard users continue through the date filters.
  open.value = false;
  if (restoreFocus) void nextTick(() => trigger.value?.focus());
}

function choose(value: string): void {
  // Publish one selected date and close the calendar without changing its timezone.
  emit('update:modelValue', value);
  close(true);
}

async function changeMonth(offset: number): Promise<void> {
  // Month navigation leaves the next visible day reachable by keyboard.
  month.value = new Date(month.value.getFullYear(), month.value.getMonth() + offset, 1);
  await nextTick();
  positionPanel();
  panel.value?.querySelector<HTMLButtonElement>('[data-date]')?.focus();
}

async function moveDay(event: KeyboardEvent, value: string): Promise<void> {
  // Arrow keys move by day or week, including across month boundaries.
  const offset = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
  if (offset === undefined) return;
  event.preventDefault();
  const date = dateFromIso(value);
  if (!date) return;
  date.setDate(date.getDate() + offset);
  if (
    date.getMonth() !== month.value.getMonth() ||
    date.getFullYear() !== month.value.getFullYear()
  )
    month.value = new Date(date.getFullYear(), date.getMonth(), 1);
  await nextTick();
  panel.value?.querySelector<HTMLButtonElement>(`[data-date="${iso(date)}"]`)?.focus();
  positionPanel();
}

function handleOutside(event: Event): void {
  // A click or focus move elsewhere dismisses the floating calendar.
  if (
    open.value &&
    event.target instanceof Node &&
    !root.value?.contains(event.target) &&
    !panel.value?.contains(event.target)
  )
    close();
}

function handleEscape(event: KeyboardEvent): void {
  // Escape cancels the picker and restores focus to the date field.
  if (open.value && event.key === 'Escape') {
    event.preventDefault();
    close(true);
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', handleOutside);
  document.addEventListener('focusin', handleOutside);
  document.addEventListener('keydown', handleEscape);
  window.addEventListener('resize', positionPanel);
  window.addEventListener('scroll', positionPanel, true);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', handleOutside);
  document.removeEventListener('focusin', handleOutside);
  document.removeEventListener('keydown', handleEscape);
  window.removeEventListener('resize', positionPanel);
  window.removeEventListener('scroll', positionPanel, true);
});
</script>

<template>
  <div ref="root" class="marketplace-date-field">
    <span class="marketplace-date-field__label">{{ label }}</span>
    <button
      :id="id"
      ref="trigger"
      type="button"
      class="marketplace-date-field__trigger marketplace-filter-control"
      :aria-label="`${label}: ${displayDate}`"
      :aria-expanded="open"
      aria-haspopup="dialog"
      :aria-controls="open ? `${id}-calendar` : undefined"
      @click="open ? close() : show()"
      @keydown.down.prevent="show"
    >
      <span>{{ displayDate }}</span
      ><CalendarDays :size="16" aria-hidden="true" />
    </button>
    <Teleport :to="root?.closest('dialog') ?? 'body'">
      <div
        v-if="open"
        :id="`${id}-calendar`"
        ref="panel"
        class="marketplace-date-field__panel"
        role="dialog"
        :aria-label="`Choose ${label.toLocaleLowerCase()}${label.toLocaleLowerCase().endsWith('date') ? '' : ' date'}`"
      >
        <div class="marketplace-date-field__month">
          <button
            type="button"
            :aria-label="`Previous month from ${monthLabel}`"
            @click="changeMonth(-1)"
          >
            <ChevronLeft :size="18" aria-hidden="true" />
          </button>
          <strong>{{ monthLabel }}</strong>
          <button
            type="button"
            :aria-label="`Next month from ${monthLabel}`"
            @click="changeMonth(1)"
          >
            <ChevronRight :size="18" aria-hidden="true" />
          </button>
        </div>
        <div class="marketplace-date-field__days" role="group" :aria-label="monthLabel">
          <span v-for="day in weekdays" :key="day" class="marketplace-date-field__weekday">{{
            day
          }}</span>
          <template v-for="(value, index) in days" :key="`${value}-${index}`">
            <button
              v-if="value"
              type="button"
              :data-date="value"
              :aria-label="
                new Intl.DateTimeFormat(undefined, { dateStyle: 'full' }).format(
                  dateFromIso(value)!,
                )
              "
              :aria-pressed="modelValue === value"
              :aria-current="iso(new Date()) === value ? 'date' : undefined"
              @click="choose(value)"
              @keydown="moveDay($event, value)"
            >
              {{ Number(value.slice(-2)) }}
            </button>
            <span v-else aria-hidden="true" />
          </template>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.marketplace-date-field {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.marketplace-date-field__label {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.marketplace-filter-panel .marketplace-date-field__label {
  font-weight: var(--font-weight-semibold);
}
.marketplace-date-field__trigger {
  display: flex;
  min-width: 0;
  min-height: var(--form-select-height);
  align-items: center;
  justify-content: space-between;
  gap: var(--space-1);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
  cursor: pointer;
}
.marketplace-date-field__trigger:hover {
  border-color: var(--border-hover);
}
.marketplace-date-field__trigger:focus-visible {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: 0 0 0 1px var(--focus-ring);
}
.marketplace-date-field__trigger span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.marketplace-date-field__trigger svg {
  flex: none;
}
.marketplace-date-field__panel {
  position: fixed;
  z-index: 1000;
  width: min(20rem, calc(100vw - var(--space-6)));
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  color: var(--fg-primary);
}
.marketplace-date-field__month {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}
.marketplace-date-field__month button,
.marketplace-date-field__days button {
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 0;
  min-height: 2.25rem;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  cursor: pointer;
}
.marketplace-date-field__month button {
  width: 2.25rem;
}
.marketplace-date-field__days {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: var(--space-1);
  text-align: center;
}
.marketplace-date-field__weekday {
  padding-block: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.marketplace-date-field__days button:hover,
.marketplace-date-field__month button:hover {
  background: var(--bg-subtle);
}
.marketplace-date-field__days button[aria-pressed='true'] {
  background: var(--entity-data-domain-background);
  color: var(--fg-heading);
  font-weight: 700;
}
.marketplace-date-field__days button[aria-current='date'] {
  box-shadow: inset 0 0 0 1px var(--border-hover);
}
.marketplace-date-field__panel button:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}
</style>
