<script setup lang="ts">
import EntityIcon from './EntityIcon.vue';
import {
  computed,
  onMounted,
  onBeforeUnmount,
  ref,
  watch,
  type ComponentPublicInstance,
} from 'vue';
import { ChevronRight, Home, Ellipsis } from '@lucide/vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import { entityForRoute } from './entityVisuals';
import { breadcrumbHref, resolveBreadcrumbs, type BreadcrumbItem } from './breadcrumbRoutes';

const props = withDefaults(
  defineProps<{
    items?: BreadcrumbItem[];
    route?: string;
    showHome?: boolean;
    homeLabel?: string;
    homeTo?: string;
    variant?: 'default' | 'overlay';
    placement?: 'external' | 'integrated';
    hierarchy?: boolean;
  }>(),
  {
    showHome: true,
    homeLabel: 'Home',
    homeTo: '#discover',
    variant: 'default',
    placement: 'external',
  },
);
const emit = defineEmits<{ navigate: [destination: string, event: MouseEvent] }>();
const overflow = ref<HTMLDetailsElement | null>(null);
const root = ref<HTMLElement>();
const capacity = ref(Number.POSITIVE_INFINITY);
let observer: ResizeObserver | undefined;
function observeWidth() {
  // Only physical paths opt into contextual overflow; unrelated page breadcrumbs retain their layout.
  observer?.disconnect();
  if (!props.hierarchy || !root.value?.parentElement) return;
  const breadcrumb = root.value;
  const container = breadcrumb.parentElement;
  if (!container) return;
  const measure = () => {
    // Reserve roughly twelve text ems per level before collapsing intermediate ancestors.
    const width = container.getBoundingClientRect().width;
    const font = Number.parseFloat(getComputedStyle(breadcrumb).fontSize);
    capacity.value = width > 0 ? Math.max(5, Math.floor(width / (font * 12))) : Infinity;
  };
  measure();
  observer = new ResizeObserver(measure);
  observer.observe(container);
}
onMounted(observeWidth);
watch(() => props.hierarchy, observeWidth, { flush: 'post' });
onBeforeUnmount(() => observer?.disconnect());
const resolvedItems = computed(() => {
  // Pages supply already-loaded entity labels; static collections share the route label registry.
  const source = props.items ?? resolveBreadcrumbs(props.route ?? '');
  const rows = source.map((item) => ({ ...item, destination: item.to ?? item.href }));
  const isHome = (item: (typeof rows)[number]) =>
    item.destination
      ? breadcrumbHref(item.destination) === breadcrumbHref(props.homeTo)
      : item.label === props.homeLabel;
  if (props.showHome && !rows.some(isHome))
    rows.unshift({ label: props.homeLabel, destination: props.homeTo });
  const current = rows.findIndex((item) => item.current);
  return rows.map((item, index) => ({
    ...item,
    isHome: isHome(item),
    entityType:
      item.entityType ??
      entityForRoute(
        item.destination ?? (index === rows.length - 1 ? window.location.hash : undefined),
      ),
    current:
      props.hierarchy && rows.length <= 2
        ? false
        : index === (current < 0 ? rows.length - 1 : current),
  }));
});
const hiddenStart = computed(() => (props.hierarchy ? (capacity.value >= 6 ? 3 : 2) : 1));
const hiddenEnd = computed(() => resolvedItems.value.length - (props.hierarchy ? 2 : 1));
const hiddenAncestors = computed(() => {
  // Keep Home, Data assets, direct parent and current; retain the root too when space permits.
  if (props.hierarchy && resolvedItems.value.length <= capacity.value) return [];
  return resolvedItems.value.length > 3
    ? resolvedItems.value.slice(hiddenStart.value, hiddenEnd.value)
    : [];
});
// Keep one disclosure reference even though it appears within the hierarchy rendering loop.
function setOverflow(element: Element | ComponentPublicInstance | null) {
  overflow.value = element instanceof HTMLDetailsElement ? element : null;
}
function closeAncestors(event?: KeyboardEvent) {
  // Escape restores focus to the disclosure; choosing an ancestor keeps ordinary link/history behavior.
  const details =
    props.hierarchy && event?.currentTarget instanceof HTMLDetailsElement
      ? event.currentTarget
      : overflow.value;
  if (!details) return;
  details.open = false;
  if (event) {
    event.preventDefault();
    if (props.hierarchy) event.stopPropagation();
    details.querySelector('summary')?.focus();
  }
}
watch(resolvedItems, () => closeAncestors());
</script>

<template>
  <nav
    ref="root"
    class="app-breadcrumb"
    :class="{
      'app-breadcrumb--overlay': variant === 'overlay' || placement === 'integrated',
      'app-breadcrumb--deep': resolvedItems.length > 3,
      'app-breadcrumb--hierarchy': hierarchy,
    }"
    :data-breadcrumb-placement="placement"
    aria-label="Breadcrumb"
  >
    <ol class="app-breadcrumb__list">
      <template v-for="(item, index) in resolvedItems" :key="`${index}-${item.label}`">
        <li v-if="index === hiddenStart && hiddenAncestors.length" class="app-breadcrumb__overflow">
          <ChevronRight class="app-breadcrumb__separator" aria-hidden="true" />
          <details :ref="setOverflow" @keydown.esc="closeAncestors">
            <summary :aria-label="`Show ${hiddenAncestors.length} hidden ancestors`">
              <Ellipsis aria-hidden="true" />
            </summary>
            <ul class="app-breadcrumb__menu">
              <li v-for="(ancestor, position) in hiddenAncestors" :key="position">
                <a
                  v-if="ancestor.destination"
                  :href="breadcrumbHref(ancestor.destination)"
                  @click="
                    emit('navigate', breadcrumbHref(ancestor.destination), $event);
                    closeAncestors();
                  "
                  ><EntityIcon
                    v-if="ancestor.entityType"
                    :entity-type="ancestor.entityType"
                    :asset-type="ancestor.assetType"
                    size="xs"
                  />{{ ancestor.label }}</a
                >
                <span v-else>{{ ancestor.label }}</span>
              </li>
            </ul>
          </details>
        </li>
        <li
          v-if="!hierarchy || !hiddenAncestors.length || index < hiddenStart || index >= hiddenEnd"
          class="app-breadcrumb__item"
          :class="{
            'app-breadcrumb__item--intermediate': index > 0 && index < resolvedItems.length - 1,
          }"
        >
          <ChevronRight v-if="index" class="app-breadcrumb__separator" aria-hidden="true" />
          <component
            :is="!item.current && item.destination ? 'a' : 'span'"
            :href="!item.current && item.destination ? breadcrumbHref(item.destination) : undefined"
            :class="item.current ? 'app-breadcrumb__current' : 'app-breadcrumb__link'"
            :aria-current="item.current ? 'page' : undefined"
            :title="item.label"
            @click="
              item.destination &&
              !item.current &&
              emit('navigate', breadcrumbHref(item.destination), $event)
            "
          >
            <Home v-if="item.isHome" class="app-breadcrumb__home" aria-hidden="true" />
            <EntityIcon
              v-else-if="item.entityType"
              :entity-type="item.entityType"
              :asset-type="item.assetType"
              size="xs"
            /><MarketplaceIcon
              v-else-if="item.icon"
              :name="item.icon"
              class="app-breadcrumb__icon"
            />
            <span class="app-breadcrumb__label">{{ item.label }}</span>
            <span v-if="item.current" class="app-breadcrumb__active-dot" aria-hidden="true" />
          </component>
        </li>
      </template>
    </ol>
  </nav>
</template>

<style scoped>
.app-breadcrumb {
  position: relative;
  display: flex;
  width: fit-content;
  max-width: 100%;
  min-width: 0;
  min-height: var(--breadcrumb-height);
  align-items: center;
  align-self: start;
  justify-self: start;
  padding-inline: var(--space-4);
  margin-bottom: var(--space-4);
  border: var(--border-width) solid var(--breadcrumb-border);
  border-radius: var(--radius-pill);
  /* Shared brand tint keeps the breadcrumb consistent between Home and catalogue pages. */
  background: var(--breadcrumb-surface);
  box-shadow: var(--breadcrumb-shadow);
  color: var(--breadcrumb-text);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
@supports ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .app-breadcrumb {
    backdrop-filter: blur(var(--breadcrumb-blur));
  }
}
.app-breadcrumb__list,
.app-breadcrumb__item,
.app-breadcrumb__link,
.app-breadcrumb__current,
.app-breadcrumb__overflow {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}
.app-breadcrumb__list {
  padding: 0;
  margin: 0;
  list-style: none;
}
.app-breadcrumb__item {
  flex: 0 1 auto;
}
.app-breadcrumb__item:first-child {
  flex-shrink: 0;
}
.app-breadcrumb__link,
.app-breadcrumb__current {
  min-height: var(--space-6);
  gap: var(--space-2);
  color: var(--breadcrumb-text);
  text-decoration: none;
}
.app-breadcrumb__current {
  color: var(--breadcrumb-current, var(--brand-text));
  font-weight: var(--font-weight-semibold);
}
.app-breadcrumb__link:hover {
  color: var(--breadcrumb-current, var(--brand-text));
}
.app-breadcrumb__label {
  /* Keep exceptionally long entity names quiet without starving the ancestor links. */
  max-width: var(--breadcrumb-label-max-width);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.app-breadcrumb__home,
.app-breadcrumb :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
}
.app-breadcrumb__home,
.app-breadcrumb__icon {
  color: var(--breadcrumb-accent, var(--brand-orange));
}
.app-breadcrumb__separator {
  width: var(--space-3);
  height: var(--space-3);
  flex-shrink: 0;
  color: var(--breadcrumb-accent, var(--brand-orange));
}
.app-breadcrumb__active-dot {
  width: var(--breadcrumb-dot-size);
  height: var(--breadcrumb-dot-size);
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: var(--breadcrumb-accent, var(--brand-orange));
  box-shadow: 0 0 0 var(--focus-width) var(--breadcrumb-soft-accent, var(--brand-soft));
}
.app-breadcrumb a:focus-visible,
.app-breadcrumb summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  border-radius: var(--radius-sm);
}
.app-breadcrumb__overflow {
  display: none;
  flex-shrink: 0;
}
.app-breadcrumb summary {
  display: flex;
  min-width: var(--space-6);
  min-height: var(--space-6);
  align-items: center;
  justify-content: center;
  cursor: pointer;
  list-style: none;
}
.app-breadcrumb summary::-webkit-details-marker {
  display: none;
}
.app-breadcrumb summary svg {
  /* Hidden-ancestor navigation is an actionable control, so its glyph needs stronger contrast. */
  color: var(--breadcrumb-current, var(--brand-text));
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.app-breadcrumb__menu {
  position: absolute;
  z-index: var(--breadcrumb-menu-layer);
  top: 100%;
  left: 0;
  display: grid;
  width: max-content;
  max-width: 100%;
  padding: var(--space-2);
  margin: var(--space-1) 0 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--neutral-000);
  box-shadow: var(--breadcrumb-shadow);
  list-style: none;
}
.app-breadcrumb__menu a,
.app-breadcrumb__menu span {
  display: flex;
  min-height: var(--form-select-height);
  align-items: center;
  padding-inline: var(--space-2);
  color: var(--breadcrumb-current, var(--brand-text));
  overflow-wrap: anywhere;
}
/* Physical paths reuse the disclosure while preserving their application and nearest-parent context. */
.app-breadcrumb--hierarchy {
  z-index: var(--breadcrumb-menu-layer);
}
.app-breadcrumb--hierarchy .app-breadcrumb__overflow {
  display: flex;
}
.app-breadcrumb--hierarchy .app-breadcrumb__menu {
  background: var(--bg-surface);
}
@media (max-width: 720px) {
  .app-breadcrumb {
    min-height: var(--form-select-height);
    padding-inline: var(--space-3);
  }
  .app-breadcrumb__link,
  .app-breadcrumb__current,
  .app-breadcrumb summary {
    min-height: var(--form-select-height);
  }
  .app-breadcrumb__link[href] {
    min-width: var(--form-select-height);
  }
  .app-breadcrumb--deep .app-breadcrumb__overflow {
    display: flex;
  }
  .app-breadcrumb--deep .app-breadcrumb__item--intermediate {
    display: none;
  }
  .app-breadcrumb--hierarchy.app-breadcrumb--deep .app-breadcrumb__item--intermediate {
    display: flex;
  }
  .app-breadcrumb--hierarchy .app-breadcrumb__list,
  .app-breadcrumb--hierarchy .app-breadcrumb__item {
    gap: var(--space-1);
  }
  .app-breadcrumb--hierarchy .app-breadcrumb__item:not(:first-child) {
    flex: 1 1 0;
  }
  .app-breadcrumb--hierarchy .app-breadcrumb__link,
  .app-breadcrumb--hierarchy .app-breadcrumb__current {
    gap: var(--space-1);
  }
}
@media (max-width: 360px) {
  /* Two compact rows keep parent and current names useful on the smallest screens. */
  .app-breadcrumb--hierarchy .app-breadcrumb__list {
    flex-wrap: wrap;
  }
  .app-breadcrumb--hierarchy .app-breadcrumb__item:not(:first-child) {
    flex-basis: calc(var(--space-8) + var(--space-8));
  }
}
</style>
