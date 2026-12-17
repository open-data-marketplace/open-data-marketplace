<script setup lang="ts">
import '../../styles/discover-themes.css';
import EntityIcon from '../shared/EntityIcon.vue';
import { entityVisualTokens } from '../shared/entityVisuals';
import { favoriteIds, setDataProductFavorite } from '../../services/dataProductActions';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import { useSearchSuggestions } from '../../composables/useSearchSuggestions';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplaceSearchTypeahead from '../search/MarketplaceSearchTypeahead.vue';
import { sampleDomains, sampleProducts } from '../../data/marketplace';
import { listDomains, type Domain } from '../../services/domains';
import { getDataProduct, queryDataProducts, type DataProduct } from '../../services/dataProducts';
import {
  listRecentMarketplaceActivities,
  type MarketplaceRecentActivity,
} from '../../services/marketplaceActivities';
import {
  searchResultRoute,
  searchScopes,
  searchScopeTypes as suggestionTypes,
  searchRouteSlugs,
  type SearchResultItem,
} from '../../services/search';
import AppSelect from '../shared/AppSelect.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceCard from './MarketplaceCard.vue';
import { lazyComponent } from '../shared/lazyComponent';
import leafPhoto from '../../assets/branding/heroes/marketplace-leaf-city.webp';
import { branding, heroStyle } from '../../services/branding';

// Load the full activity feed only when the user opens it.
const RecentActivityPage = lazyComponent(() => import('./RecentActivityPage.vue'));

// Use the responsive bundled crop until an administrator chooses artwork or a focal point.
const landingHeroStyle = computed(() => {
  const profile = branding.value;
  const style = heroStyle(profile);
  if (profile.hero || profile.focal_x !== 100 || profile.focal_y !== 50) return style;
  return {
    ...style,
    backgroundPosition: 'var(--nn-bundled-hero-position)',
    backgroundSize: 'var(--nn-bundled-hero-size)',
  };
});

const props = defineProps<{ route: string }>();
const emit = defineEmits<{
  navigate: [route: string];
  support: [];
}>();
// Keep this decorative photo mask unique when a welcome view is mounted more than once.
const leafIllustrationId = useId();
// Both appearances retain the supplied city scene; shared theme roles supply the translucent glaze.
const failedLeafPhoto = ref<string>();
const query = ref('');
const scope = ref('all');
const scopeOptions = [{ value: 'all', label: 'All' }, ...searchScopes];
const searchChips = ref<HTMLElement | null>(null);
// Keep only complete shortcuts visible; every category remains available in Search scope.
watch(
  searchChips,
  (row, _, onCleanup) => {
    if (!row) return;
    const chips = Array.from(row.querySelectorAll<HTMLButtonElement>('.chip'));
    const observer = new ResizeObserver(() => {
      const right =
        row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight);
      chips.forEach((chip) => {
        const hidden = chip.getBoundingClientRect().right > right;
        chip.style.visibility = hidden ? 'hidden' : '';
        if (hidden && chip === document.activeElement) {
          searchForm.value?.querySelector<HTMLInputElement>('input')?.focus();
        }
      });
    });
    observer.observe(row);
    chips.forEach((chip) => observer.observe(chip));
    onCleanup(() => observer.disconnect());
  },
  { flush: 'post' },
);
// Back from a suggestion restores the landing query and category through the existing URL-state owner.
usePersistentViewState(
  'discover',
  { q: query, scope },
  {
    scope: { values: scopeOptions.map((option) => option.value) },
  },
);
const suggestionsOpen = ref(false);
const activeSuggestionIndex = ref(-1);
// Reuse shared request lifecycle handling; the page owns disclosure and navigation only.
const searchForm = ref<HTMLFormElement | null>(null);
const suggestionListId = `marketplace-suggestions-${useId()}`;
const selectedSuggestionType = computed(() => suggestionTypes[scope.value]);
const suggestionSearch = useSearchSuggestions(
  query,
  selectedSuggestionType,
  computed(() => props.route === 'discover'),
);
const {
  items: visibleSuggestions,
  loading: suggestionsLoading,
  error: suggestionsError,
} = suggestionSearch;
const helpDialog = ref<HTMLDialogElement | null>(null);
const helpKind = ref('support');
const saved = computed(() => favoriteIds.value.map(String));
const favoriteError = ref('');
const requests = ref<string[]>([]);
const domains = ref<Domain[]>([]);
const dataProducts = ref<DataProduct[]>([]);
const productCounts = ref(new Map<number, number>());
const domainsLoading = ref(true);
const domainsError = ref('');
const recentActivities = ref<MarketplaceRecentActivity[]>([]);
// Anonymous activity is intentionally unavailable, rather than an unfinished request.
const activitiesLoading = ref(!anonymousVisitor.value);
const activitiesError = ref('');
const activityLabels = {
  data_product: 'Data product',
  business_term: 'Business term',
  domain: 'Domain',
  glossary: 'Glossary',
  use_case: 'Use case',
};
const activityActions = {
  view: 'Viewed',
  open: 'Opened',
  favorite: 'Favorited',
  search_click: 'Clicked from search',
};
const activityEntries = computed(() =>
  recentActivities.value.slice(0, 6).map((entry) => ({
    id: entry.id,
    name: entry.entity_name ?? `${activityLabels[entry.entity_type]} #${entry.entity_id}`,
    route: activityRoute(entry),
    entityType: entry.entity_type,
    action: activityActions[entry.event_type],
    time: activityTime(entry.timestamp),
  })),
);
const productCards = computed(() =>
  dataProducts.value.map((product) => ({
    kind: 'product' as const,
    id: String(product.id),
    name: product.name,
    description: product.definition,
    icon: product.icon,
    status: product.certification_status ? 'Certified' : 'Not certified',
    domain:
      domains.value.find((domain) => domain.id === product.domain_id)?.name ?? 'Unknown domain',
    date: new Date(product.last_updated).toLocaleDateString('en-GB', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    }),
  })),
);
const domainCards = computed(() => {
  const counts = productCounts.value;
  return domains.value.map((domain) => ({
    kind: 'domain' as const,
    id: String(domain.id),
    name: domain.name,
    description: domain.description,
    icon: domain.icon ?? 'layers-3',
    count: counts.get(domain.id) ?? 0,
  }));
});
const selectedDomain = computed(() =>
  [...domainCards.value, ...(anonymousVisitor.value ? [] : sampleDomains)].find(
    (domain) => `domain/${domain.id}` === props.route,
  ),
);
const selectedProduct = computed(() =>
  [...productCards.value, ...(anonymousVisitor.value ? [] : sampleProducts)].find(
    (product) => `product/${product.id}` === props.route,
  ),
);
const pageTitle = computed(
  () =>
    selectedDomain.value?.name ??
    selectedProduct.value?.name ??
    {
      products: 'Data products',
      activity: 'Recent activity',
      requests: 'My requests',
      saved: 'My products',
    }[props.route] ??
    'Page not found',
);
const breadcrumbItems = computed(() => {
  if (props.route === 'discover') return [{ label: 'Home' }];
  if (selectedDomain.value)
    return [
      { label: 'Home', href: '#discover' },
      { label: 'Domains', href: '#domains' },
      { label: selectedDomain.value.name },
    ];
  if (selectedProduct.value)
    return [
      { label: 'Home', href: '#discover' },
      { label: 'Data Products', href: '#products' },
      { label: selectedProduct.value.name },
    ];
  const routeLabels: Record<string, string> = {
    activity: 'Recent activity',
    requests: 'My requests',
    saved: 'My products',
  };
  return [
    { label: 'Home', href: '#discover' },
    { label: routeLabels[props.route] ?? pageTitle.value },
  ];
});
const pageCards = computed(() =>
  props.route === 'requests'
    ? sampleProducts.filter((product) => requests.value.includes(product.id))
    : props.route === 'products'
      ? sampleProducts
      : [],
);
const valuePropositions = [
  {
    icon: 'shield',
    title: 'Trusted & governed',
    description: 'High-quality data, curated by experts',
  },
  {
    icon: 'users',
    title: 'Collaborate easily',
    description: 'Find owners and work together with confidence',
  },
  {
    icon: 'bulb',
    title: 'Create value',
    description: 'Turn data into insights that make a difference',
  },
  {
    icon: 'leaf',
    title: 'A more sustainable future',
    description: 'Enabling better decisions for our customers, colleagues and society',
  },
];
const explorationLinks = computed(() => [
  {
    entityType: 'data_product' as const,
    title: 'Data products',
    description: `Browse ready-to-use data products across ${branding.value.organization_short_name}`,
    route: 'products',
  },
  {
    entityType: 'data_domain' as const,
    title: 'Data domains',
    description: 'Find data by business domain',
    route: 'domains',
  },
  {
    entityType: 'business_term' as const,
    title: 'Business terms',
    description: 'Understand key concepts and definitions',
    route: 'glossary',
  },
  {
    entityType: 'use_case' as const,
    title: 'Use cases',
    description: `See how data creates value across ${branding.value.organization_short_name}`,
    route: 'use-cases',
  },
]);

function openHelp(kind: string) {
  helpKind.value = kind;
  helpDialog.value?.showModal();
}
async function toggleSaved(id: string) {
  // Legacy detail aliases share the same account-owned bookmark operation as canonical detail pages.
  favoriteError.value = '';
  try {
    await setDataProductFavorite(Number(id), !saved.value.includes(id));
  } catch {
    favoriteError.value = 'Unable to update favorites.';
  }
}

function selectSuggestion(item: SearchResultItem) {
  closeSuggestions();
  emit('navigate', searchResultRoute(item));
}

function submitSearch() {
  // Carry the discovery category into the results page's existing URL filter contract.
  const value = query.value.trim();
  if (!value) return;
  closeSuggestions();
  const params = new URLSearchParams({ q: value });
  const selectedType = suggestionTypes[scope.value];
  if (selectedType) params.set('type', searchRouteSlugs[selectedType]);
  emit('navigate', `search?${params}`);
}

function handleSearchKeydown(event: KeyboardEvent) {
  // Composition input belongs to the user's text editor until the IME commits it.
  if (event.isComposing) return;
  if (event.key === 'ArrowDown' && suggestionsOpen.value && visibleSuggestions.value.length) {
    event.preventDefault();
    activeSuggestionIndex.value =
      (activeSuggestionIndex.value + 1) % visibleSuggestions.value.length;
  } else if (event.key === 'ArrowUp' && suggestionsOpen.value && visibleSuggestions.value.length) {
    event.preventDefault();
    activeSuggestionIndex.value =
      activeSuggestionIndex.value <= 0
        ? visibleSuggestions.value.length - 1
        : activeSuggestionIndex.value - 1;
  } else if (event.key === 'Escape') {
    event.preventDefault();
    closeSuggestions();
  } else if (event.key === 'Enter' && activeSuggestionIndex.value >= 0) {
    event.preventDefault();
    const item = visibleSuggestions.value[activeSuggestionIndex.value];
    if (item) selectSuggestion(item);
  }
}

function activityRoute(entry: MarketplaceRecentActivity): string | null {
  if (!entry.entity_name) return null;
  switch (entry.entity_type) {
    case 'data_product':
      return `products/${entry.entity_id}`;
    case 'domain':
      return `domains/${entry.entity_id}`;
    case 'glossary':
      return `glossary/${entry.entity_id}`;
    case 'business_term':
      return entry.glossary_id ? `glossary/${entry.glossary_id}` : null;
    case 'use_case':
      return `use-cases/${entry.entity_id}`;
    default:
      return null;
  }
}

function activityTime(timestamp: string): string {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(timestamp).getTime()) / 1000));
  if (seconds < 60) return 'Just now';
  const formatter = new Intl.RelativeTimeFormat('en', { numeric: 'always' });
  if (seconds < 3600) return formatter.format(-Math.floor(seconds / 60), 'minute');
  if (seconds < 86400) return formatter.format(-Math.floor(seconds / 3600), 'hour');
  return formatter.format(-Math.floor(seconds / 86400), 'day');
}

async function loadRecentActivities() {
  if (anonymousVisitor.value) {
    activitiesLoading.value = false;
    return;
  }
  activitiesLoading.value = true;
  activitiesError.value = '';
  try {
    const result = await listRecentMarketplaceActivities();
    if (!Array.isArray(result)) throw new Error('Recent activity response was invalid.');
    recentActivities.value = result;
  } catch {
    activitiesError.value = 'Recent activity could not be loaded.';
  } finally {
    activitiesLoading.value = false;
  }
}

async function loadDomains() {
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    // Legacy detail routes need one product or aggregate counts, never the whole catalogue.
    const productId = /^product\/(\d+)$/.exec(props.route)?.[1];
    const [loadedDomains, result, product] = await Promise.all([
      listDomains(),
      queryDataProducts({ limit: 1 }),
      productId ? getDataProduct(Number(productId)) : Promise.resolve(null),
    ]);
    domains.value = loadedDomains;
    dataProducts.value = product ? [product] : [];
    productCounts.value = new Map(result.facets.domains.map((domain) => [domain.id, domain.count]));
  } catch (caught) {
    domainsError.value = caught instanceof Error ? caught.message : 'Unable to load domains.';
  } finally {
    domainsLoading.value = false;
  }
}

watch(
  () => props.route,
  (route) => {
    if (route === 'discover' && !anonymousVisitor.value) void loadRecentActivities();
    if (/^(?:domain|product)\/\d+$/.test(route)) void loadDomains();
  },
  { immediate: true },
);
function closeSuggestions() {
  // Dismissed or superseded requests must not reopen the panel after navigation or Escape.
  suggestionsOpen.value = false;
  activeSuggestionIndex.value = -1;
  suggestionSearch.cancel();
}
function focusSearch() {
  // Refocusing may reuse the current completed response; cancelled reads restart on demand.
  if (!suggestionSearch.eligible.value) return;
  suggestionsOpen.value = true;
  if (!suggestionSearch.loading.value && !suggestionSearch.hasSearched.value)
    suggestionSearch.refresh();
}
function outsideSearch(event: PointerEvent) {
  // Pointer dismissal does not interfere with the scope selector's teleported options.
  if (
    !searchForm.value?.contains(event.target as Node) &&
    !(event.target as Element)?.closest('.app-select__menu')
  )
    closeSuggestions();
}
function leaveSearch(event: FocusEvent) {
  // Tab follows ordinary controls; leaving the entire search area closes the disclosure.
  if (
    !searchForm.value?.contains(event.relatedTarget as Node | null) &&
    !(event.relatedTarget as Element | null)?.closest('.app-select__menu')
  )
    closeSuggestions();
}
watch(
  [query, scope, () => props.route],
  () => {
    activeSuggestionIndex.value = -1;
    suggestionsOpen.value = suggestionSearch.eligible.value;
  },
  { flush: 'sync' },
);
onMounted(() => document.addEventListener('pointerdown', outsideSearch));
onUnmounted(() => document.removeEventListener('pointerdown', outsideSearch));
</script>

<template>
  <div v-if="route === 'discover'" class="welcome">
    <section
      class="hero"
      :class="{
        'hero--typeahead-open': suggestionsOpen,
        'hero--bundled-artwork': !branding.hero,
      }"
      :style="landingHeroStyle"
      aria-labelledby="hero-title"
    >
      <div class="container hero-inner page-header--hero">
        <AppBreadcrumb class="hero-breadcrumb" :items="breadcrumbItems" placement="integrated" />
        <div class="hero-copy">
          <h1 id="hero-title" class="page-header__title">{{ branding.headline }}</h1>
          <p class="hero-description page-header__description">
            {{ branding.introduction }}
          </p>
        </div>
        <div class="hero-brand" aria-hidden="true">
          <span>Discover. Govern.<br />Share. Reuse.</span><i />
        </div>
        <form
          ref="searchForm"
          class="search-form"
          role="search"
          @submit.prevent="submitSearch"
          @focusout="leaveSearch"
        >
          <label class="sr-only" for="marketplace-search">Search the marketplace</label>
          <div
            class="search-control"
            :class="{ 'search-control--suggestions-open': suggestionsOpen }"
          >
            <MarketplaceIcon name="search" />
            <input
              id="marketplace-search"
              v-model="query"
              type="search"
              placeholder="Search data assets, products, terms, domains..."
              autocomplete="off"
              role="combobox"
              aria-autocomplete="list"
              :aria-controls="suggestionListId"
              maxlength="255"
              @focus="focusSearch"
              :aria-expanded="suggestionsOpen"
              :aria-activedescendant="
                suggestionsOpen && activeSuggestionIndex >= 0
                  ? `${suggestionListId}-${activeSuggestionIndex}`
                  : undefined
              "
              @keydown="handleSearchKeydown"
            />
            <AppSelect
              id="search-scope"
              v-model="scope"
              label="Search scope"
              :options="scopeOptions"
              menu-width="content"
              label-hidden
              size="compact"
            />
            <button class="hero-search-button" type="submit">Search</button>
          </div>
          <MarketplaceSearchTypeahead
            v-if="suggestionsOpen"
            :items="visibleSuggestions"
            :active-index="activeSuggestionIndex"
            :loading="suggestionsLoading"
            :error="suggestionsError"
            :list-id="suggestionListId"
            :anchor="searchForm"
            @choose="selectSuggestion"
            @all="submitSearch"
          />
        </form>
        <div ref="searchChips" class="search-chips" aria-label="Search categories">
          <button
            v-for="option in searchScopes"
            :key="option.value"
            class="chip"
            type="button"
            :aria-pressed="scope === option.value"
            @click="scope = scope === option.value ? 'all' : option.value"
          >
            <MarketplaceIcon name="search" class="icon-small" />{{ option.label }}
          </button>
        </div>
      </div>
    </section>
    <div class="container marketplace-layout welcome-layout">
      <div class="marketplace-main welcome-main">
        <section class="marketplace-feature" aria-labelledby="marketplace-feature-title">
          <div class="marketplace-feature__content">
            <p class="marketplace-feature__eyebrow">Turn data into opportunity</p>
            <h2 id="marketplace-feature-title" class="marketplace-feature__title">
              <span>Trusted data</span>{{ ' ' }}
              <span>for a brighter tomorrow</span>
            </h2>
            <p class="marketplace-feature__text">
              Explore governed data products, gain insights and help create value for our customers,
              colleagues and society.
            </p>
            <a
              class="button marketplace-feature__cta"
              href="#products"
              @click.prevent="emit('navigate', 'products')"
            >
              Explore the marketplace
              <MarketplaceIcon name="arrow" class="icon-small" />
            </a>
          </div>
          <div class="marketplace-feature__visual" aria-hidden="true">
            <!-- Keep the approved folded leaf silhouette and city scene across appearance changes. -->
            <svg
              class="marketplace-feature__leaf"
              viewBox="0 0 480 300"
              preserveAspectRatio="xMidYMid meet"
              aria-hidden="true"
              focusable="false"
            >
              <defs>
                <clipPath :id="`${leafIllustrationId}-photo`">
                  <path
                    d="M12 286C28 254 22 207 47 143C80 54 154 21 304 16C291 68 291 119 255 161C215 210 149 237 80 252C45 259 25 270 12 286Z"
                  />
                </clipPath>
                <linearGradient
                  :id="`${leafIllustrationId}-fold`"
                  x1="94%"
                  y1="0%"
                  x2="18%"
                  y2="100%"
                >
                  <stop
                    offset="0"
                    stop-color="var(--landing-leaf-fold-start)"
                    stop-opacity="var(--landing-leaf-fold-start-opacity)"
                  />
                  <stop
                    offset="0.32"
                    stop-color="var(--landing-leaf-fold-mid)"
                    stop-opacity="var(--landing-leaf-fold-mid-opacity)"
                  />
                  <stop
                    offset="0.68"
                    stop-color="var(--landing-leaf-fold-highlight)"
                    stop-opacity="var(--landing-leaf-fold-highlight-opacity)"
                  />
                  <stop
                    offset="1"
                    stop-color="var(--landing-leaf-fold-end)"
                    stop-opacity="var(--landing-leaf-fold-end-opacity)"
                  />
                </linearGradient>
              </defs>
              <path
                d="M142 236C190 198 246 146 277 113C287 93 295 76 302 64C343 50 388 57 442 51C421 84 412 119 388 145C346 188 272 226 142 236Z"
                :fill="`url(#${leafIllustrationId}-fold)`"
              />
              <!-- Keep the silhouette visible while the themed photo loads or if the request fails. -->
              <g :clip-path="`url(#${leafIllustrationId}-photo)`">
                <rect x="12" y="16" width="292" height="270" fill="var(--landing-leaf-fold-mid)" />
                <!-- The dedicated asset contains only the supplied skyline and greenery. -->
                <image
                  v-if="failedLeafPhoto !== leafPhoto"
                  class="marketplace-feature__photo"
                  :href="leafPhoto"
                  x="12"
                  y="16"
                  width="292"
                  height="270"
                  preserveAspectRatio="xMidYMid slice"
                  @error="failedLeafPhoto = leafPhoto"
                />
                <!-- A translucent brand glaze keeps the building visible in every installation palette. -->
                <rect
                  class="marketplace-feature__photo-glaze"
                  x="12"
                  y="16"
                  width="292"
                  height="270"
                  fill="var(--landing-leaf-photo-tint)"
                  opacity="var(--landing-leaf-photo-tint-opacity)"
                />
              </g>
            </svg>
          </div>
        </section>

        <div class="welcome-discovery">
          <section class="start-exploring" aria-labelledby="start-exploring-title">
            <header class="start-exploring__header">
              <h2 id="start-exploring-title">Start exploring</h2>
              <p>Take the next step based on what you need.</p>
            </header>
            <div class="explore-grid">
              <a
                v-for="item in explorationLinks"
                :key="item.route"
                class="explore-card"
                :style="{ '--explore-accent': entityVisualTokens(item.entityType).color }"
                :href="`#${item.route}`"
                @click.prevent="emit('navigate', item.route)"
              >
                <EntityIconBadge :entity-type="item.entityType" size="medium" />
                <span class="explore-card__content">
                  <span class="explore-card__title">{{ item.title }}</span>
                  <span class="explore-card__description">{{ item.description }}</span>
                </span>
                <span class="explore-card__action">Explore <span aria-hidden="true">→</span></span>
              </a>
            </div>
          </section>

          <!-- Discovery actions come first; benefits reinforce the choice below them. -->
          <section class="value-strip" aria-label="Marketplace benefits">
            <article v-for="item in valuePropositions" :key="item.title" class="value-strip__item">
              <MarketplaceIcon :name="item.icon" class="value-strip__icon" />
              <div>
                <h3>{{ item.title }}</h3>
                <p>{{ item.description }}</p>
              </div>
            </article>
          </section>
        </div>
      </div>
      <aside class="right-rail" aria-label="Marketplace information">
        <section class="purpose-panel">
          <span class="feature-icon-slot"
            ><span class="feature-icon"><MarketplaceIcon name="leaf" class="purpose-icon" /></span
          ></span>
          <h2>Trusted data for a brighter tomorrow</h2>
          <p>
            We make data findable, understandable and usable &ndash; to power better decisions
            across {{ branding.organization_short_name }}.
          </p>
          <button class="text-link" type="button" @click="openHelp('purpose')">
            Learn more<MarketplaceIcon name="arrow" class="icon-small" />
          </button>
        </section>
        <section class="activity-panel" :aria-busy="activitiesLoading">
          <div class="section-heading">
            <h2>Recent activity</h2>
            <a class="text-link" href="#activity" @click.prevent="emit('navigate', 'activity')"
              >View all<MarketplaceIcon name="arrow" class="icon-small"
            /></a>
          </div>
          <p v-if="anonymousVisitor" class="metadata">
            <button class="text-link" type="button" @click="requestSignIn()">
              Sign in to see your recent activity
            </button>
          </p>
          <p v-else-if="activitiesLoading" class="metadata" role="status">
            Loading recent activity...
          </p>
          <div v-else-if="activitiesError">
            <p class="metadata" role="alert">{{ activitiesError }}</p>
            <button class="text-link" type="button" @click="loadRecentActivities">Retry</button>
          </div>
          <p v-else-if="!activityEntries.length" class="metadata">No recent activity yet.</p>
          <ul v-else class="activity-list">
            <li v-for="entry in activityEntries" :key="entry.id" class="activity-entry">
              <EntityIcon
                :entity-type="entry.entityType"
                size="sm"
                variant="soft"
                class="icon-container"
              />
              <div>
                <a
                  v-if="entry.route"
                  :href="`#${entry.route}`"
                  @click.prevent="emit('navigate', entry.route)"
                  >{{ entry.name }}</a
                ><span v-else>{{ entry.name }}</span
                ><span class="metadata">{{ entry.action }} &middot; {{ entry.time }}</span>
              </div>
            </li>
          </ul>
        </section>
      </aside>
    </div>
  </div>
  <RecentActivityPage
    v-else-if="route === 'activity'"
    @navigate="emit('navigate', $event)"
    @support="emit('support')"
  />
  <section v-else class="container page-view" aria-labelledby="page-title">
    <AppBreadcrumb :items="breadcrumbItems" />
    <div class="page-title-row">
      <EntityIconBadge v-if="selectedProduct" entity-type="data_product" size="medium" />
      <h1 id="page-title" class="page-header__title">{{ pageTitle }}</h1>
    </div>
    <p class="page-description domain-description">
      {{ selectedDomain?.description ?? selectedProduct?.description ?? '' }}
    </p>
    <div v-if="selectedProduct">
      <div class="detail-metadata">
        <span
          class="badge"
          :class="selectedProduct.status === 'Certified' ? 'badge-success' : 'badge-warning'"
          >{{ selectedProduct.status }}</span
        ><span class="metadata"
          >{{ selectedProduct.domain }} &middot; Updated {{ selectedProduct.date }}</span
        >
      </div>
      <div class="detail-actions">
        <button
          class="button"
          type="button"
          :disabled="requests.includes(selectedProduct.id)"
          @click="requests.push(selectedProduct.id)"
        >
          {{ requests.includes(selectedProduct.id) ? 'Requested' : 'Request access'
          }}<MarketplaceIcon name="arrow" class="icon-small" /></button
        ><button
          v-if="/^[1-9]\d*$/.test(selectedProduct.id)"
          class="button button-secondary"
          type="button"
          :aria-pressed="saved.includes(selectedProduct.id)"
          @click="toggleSaved(selectedProduct.id)"
        >
          <MarketplaceIcon name="bookmark" />{{
            saved.includes(selectedProduct.id) ? 'Remove from my products' : 'Save to my products'
          }}
        </button>
      </div>
    </div>
    <div v-else-if="pageCards.length" class="card-grid">
      <MarketplaceCard
        v-for="item in pageCards"
        :key="item.id"
        :item="item"
        @navigate="emit('navigate', $event)"
      />
    </div>
    <p v-if="favoriteError" role="alert">{{ favoriteError }}</p>
    <div v-if="!selectedDomain && !selectedProduct && !pageCards.length" class="empty-state">
      <h3>
        {{
          route === 'saved'
            ? 'No saved products yet.'
            : route === 'requests'
              ? 'No requests yet.'
              : 'No results available.'
        }}
      </h3>
      <a
        class="button button-secondary"
        href="#products"
        @click.prevent="emit('navigate', 'products')"
        >Browse data products</a
      >
    </div>
  </section>
  <dialog ref="helpDialog" aria-labelledby="help-title">
    <button
      class="icon-button dialog-close"
      type="button"
      aria-label="Close help"
      title="Close help"
      @click="helpDialog?.close()"
    >
      &times;
    </button>
    <MarketplaceIcon name="leaf" class="purpose-icon" />
    <h2 id="help-title">
      {{ helpKind === 'purpose' ? 'Trusted data for a brighter tomorrow' : 'Marketplace support' }}
    </h2>
    <p>
      {{
        helpKind === 'purpose'
          ? `We make data findable, understandable and usable to power better decisions across ${branding.organization_short_name}.`
          : 'Browse domains to find the right business area and connect with your data domain owner.'
      }}
    </p>
    <div class="dialog-actions">
      <a
        class="button"
        href="#domains"
        @click.prevent="
          helpDialog?.close();
          emit('navigate', 'domains');
        "
        >Browse domains<MarketplaceIcon name="arrow" class="icon-small"
      /></a>
    </div>
  </dialog>
</template>

<style scoped>
/* Landing-only surfaces preserve the shared hero and search behavior on other pages. */
.welcome {
  --fg-heading: var(--landing-hero-ink);
  --fg-muted: var(--fg-secondary);
}
.welcome .hero {
  --fg-primary: var(--landing-hero-heading);
  --fg-secondary: var(--landing-hero-secondary);
  --bg-surface: var(--landing-hero-control-background);
  /* Hero controls follow the active appearance without recoloring the rest of the catalogue. */
  --link-color: var(--landing-hero-link);
  --link-hover: var(--landing-hero-link-hover);
  --focus-ring: var(--landing-hero-link);
  --bg-subtle: var(--landing-hero-selected);
  --border-default: var(--landing-hero-control-border);
  background-image: var(--landing-hero-image);
  /* Position is supplied by the saved frontpage profile. */
}
.welcome .hero--bundled-artwork {
  --nn-bundled-hero-position: right 70%;
  --nn-bundled-hero-size: 90%;
}
.welcome .hero::before {
  background:
    linear-gradient(var(--branding-overlay, transparent), var(--branding-overlay, transparent)),
    var(--landing-hero-overlay);
}
.welcome .hero::after {
  position: absolute;
  z-index: 0;
  inset: auto 0 0;
  height: 16%;
  background: var(--landing-hero-bottom-fade);
  pointer-events: none;
  content: '';
}
.welcome .hero-inner {
  gap: var(--space-3);
  padding-block: var(--space-5);
}
.welcome .hero-copy {
  max-width: none;
  grid-column: 1 / -1;
}
.welcome .hero h1 {
  color: var(--landing-hero-heading);
  font-size: clamp(2rem, 3vw, 2.75rem);
  line-height: 1.12;
  letter-spacing: -0.035em;
  margin: 0;
}
/* A navy backing keeps the slogan readable across the building's light and dark details. */
.welcome .hero-brand {
  position: absolute;
  right: var(--app-page-padding);
  top: var(--space-10);
  padding: var(--space-4);
  border: 0;
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--landing-hero-ink) 90%, transparent);
  color: var(--neutral-000);
  font-size: var(--font-size-section-heading);
}
.welcome .hero .hero-description {
  margin: var(--space-2) 0 0;
}
.welcome .search-form {
  grid-column: 1 / -1;
  max-width: min(72%, var(--landing-search-max-width));
}
.welcome .search-chips {
  grid-column: 1 / -1;
  min-width: 0;
  overflow: clip;
}
.welcome .search-chips .chip {
  flex-shrink: 0;
}

.welcome .hero-description {
  color: var(--landing-hero-secondary);
}
.welcome .search-control {
  min-height: var(--landing-search-height);
  gap: var(--space-3);
  padding: var(--space-1) var(--space-2);
  border-color: var(--landing-hero-control-border);
  border-radius: var(--landing-search-radius);
  background: var(--landing-hero-surface);
  box-shadow: var(--landing-search-shadow);
  backdrop-filter: blur(var(--breadcrumb-blur));
}
.welcome .search-control > .icon {
  margin-left: var(--space-2);
  color: var(--brand-orange);
}
.welcome .search-control input {
  padding-block: var(--space-2);
  color: var(--landing-hero-heading);
  font-size: var(--font-size-small);
}
.welcome .search-control input::placeholder {
  color: var(--landing-hero-secondary);
}
.welcome .search-control :deep(.app-select__trigger) {
  border-radius: var(--landing-search-action-radius);
}
.welcome .search-control :deep(.app-select__trigger:focus-visible),
.welcome .search-control :deep(.app-select--open .app-select__trigger) {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: 0;
  box-shadow: none;
}
.hero-search-button {
  display: inline-flex;
  min-height: var(--landing-search-action-height);
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  padding: 0 calc(var(--space-5) - var(--space-1));
  border: var(--border-width) solid transparent;
  border-radius: var(--landing-search-action-radius);
  background: var(--landing-action);
  box-shadow: var(--landing-action-highlight);
  color: var(--neutral-000);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  transition:
    background-color var(--motion),
    box-shadow var(--motion);
}
.hero-search-button:hover:not(:disabled) {
  background: var(--landing-action-hover);
  color: var(--neutral-000);
  box-shadow: 0 0 0 var(--space-1) var(--brand-soft-ring);
}
.hero-search-button:active:not(:disabled) {
  background: var(--landing-action-active);
}
.hero-search-button:focus-visible {
  outline: var(--focus-width) solid var(--landing-hero-link);
  outline-offset: var(--focus-offset);
}
@media (max-width: 768px) {
  .welcome .hero--bundled-artwork {
    --nn-bundled-hero-position: 65% center;
    --nn-bundled-hero-size: cover;
  }
  .hero-search-button {
    min-height: var(--form-select-height);
  }
  .welcome .search-form {
    max-width: 100%;
  }
  .welcome .hero-brand {
    display: none;
  }
  .welcome .hero::before {
    background:
      linear-gradient(var(--branding-overlay, transparent), var(--branding-overlay, transparent)),
      var(--landing-hero-overlay-mobile);
  }
}
@media (max-width: 540px) {
  .welcome .search-control {
    display: grid;
    grid-template-columns: var(--icon-size-control) minmax(0, 1fr) auto;
  }
  .welcome .search-control > .icon {
    grid-column: 1;
    margin-left: 0;
  }
  .welcome .search-control input {
    grid-column: 2 / -1;
  }
  .welcome .search-control > :deep(.app-select) {
    grid-column: 1 / 3;
    width: 100%;
  }
  .hero-search-button {
    grid-column: 3;
  }
}

.search-form {
  position: relative;
  z-index: 2;
}
.welcome .search-control:focus-within {
  --focus-ring: var(--landing-hero-link);
  --focus-ring-soft: var(--brand-soft-ring);
  outline: var(--border-width) solid var(--landing-hero-link);
  outline-offset: var(--border-width);
}
.welcome .search-control--suggestions-open {
  border-color: var(--brand-orange);
  box-shadow:
    0 0 0 var(--border-width) var(--brand-soft-ring),
    var(--landing-search-shadow);
}
.welcome .hero--typeahead-open {
  z-index: 1;
}
.hero-breadcrumb {
  grid-column: 1 / -1;
}
.page-title-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.page-title-row h1 {
  margin: 0;
}

.welcome .marketplace-layout {
  grid-template-columns: minmax(0, 2.7fr) minmax(280px, 1fr);
  align-items: start;
  gap: var(--space-4);
  padding-top: var(--space-4);
}

.welcome .right-rail {
  gap: var(--space-4);
  padding-top: 0;
}

.marketplace-feature {
  position: relative;
  isolation: isolate;
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  overflow: hidden;
  border: var(--border-width) solid var(--landing-card-border);
  border-radius: var(--radius-card);
  background: var(--landing-promo-surface);
  box-shadow: var(--landing-card-shadow);
}

.marketplace-feature__content {
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  padding: var(--space-4) var(--space-5);
}

.marketplace-feature__eyebrow {
  margin: 0 0 var(--space-3);
  padding: 6px 12px;
  border-radius: var(--radius-pill);
  background: var(--landing-promo-label-surface);
  color: var(--landing-promo-label-text);
  box-shadow: inset 0 0 0 var(--border-width) var(--landing-promo-label-border);
  font-size: var(--font-size-badge);
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1;
  text-transform: uppercase;
}

.marketplace-feature__title {
  margin: 0;
  color: var(--fg-heading);
  font-size: clamp(2rem, 2.5vw, 2.25rem);
  font-weight: 750;
  letter-spacing: -0.035em;
  line-height: 1;
}

.marketplace-feature__title span {
  display: block;
}

.marketplace-feature__text {
  max-width: 390px;
  margin: var(--space-3) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}

.marketplace-feature__cta {
  background: var(--landing-action);
  box-shadow: var(--landing-action-highlight);
  color: var(--neutral-000);
  margin-top: var(--space-3);
  text-decoration: none;
}

.marketplace-feature__cta:hover {
  background: var(--landing-action-hover);
  color: var(--neutral-000);
}
.marketplace-feature__cta:active {
  background: var(--landing-action-active);
}
.marketplace-feature__visual {
  position: relative;
  min-width: 0;
}

.marketplace-feature__leaf {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.welcome .purpose-panel {
  border: var(--border-width) solid var(--landing-card-border);
  border-radius: var(--radius-card);
  background: var(--landing-side-surface);
  box-shadow: var(--landing-card-shadow);
  padding: var(--space-5);
}
.welcome .purpose-panel h2 {
  margin-block: var(--space-3);
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  line-height: 1.25;
}

.welcome .purpose-panel .feature-icon-slot {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
  margin-bottom: var(--space-3);
}
.welcome .purpose-panel .feature-icon {
  background: transparent;
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.welcome .purpose-panel p {
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.welcome .activity-list {
  gap: 0;
}
.welcome .activity-panel .section-heading {
  margin-bottom: var(--space-2);
}
.welcome .value-strip__icon {
  color: var(--brand-navigation-text);
}

.welcome .purpose-icon,
.value-strip__icon {
  color: var(--brand-navigation-text);
}
.welcome .purpose-panel .text-link,
.welcome .activity-panel .text-link {
  color: var(--brand-navigation-text);
}
.welcome .activity-panel {
  padding: var(--space-4);
  box-shadow: var(--landing-card-shadow);
}
.welcome .activity-entry + .activity-entry {
  border-top: var(--border-width) solid var(--border-subtle);
}
.welcome .activity-entry {
  padding-block: var(--space-2);
}
.value-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: var(--space-4) 4px 0;
  padding: var(--space-3) 0 var(--space-4);
}

.value-strip__item {
  display: grid;
  min-width: 0;
  grid-template-columns: 30px minmax(0, 1fr);
  align-content: start;
  gap: var(--space-2);
  padding: var(--space-2);
}

.value-strip__item + .value-strip__item {
  border-left: 1px solid var(--border-default);
}

.value-strip__icon {
  width: 30px;
  height: 30px;
  color: var(--link-color);
  stroke-width: 1.6;
}

.value-strip__item h3 {
  margin: 2px 0 5px;
  color: var(--fg-heading);
  font-size: var(--font-size-badge);
  font-weight: 700;
}

.value-strip__item p {
  margin: 0;
  color: var(--fg-muted);
  font-size: 11px;
  line-height: 1.45;
}

.start-exploring__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: 1.375rem;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.start-exploring__header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

/* Equal discovery cards retain entity identity while keeping the destination easy to scan. */
.explore-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin-top: var(--space-3);
}

.explore-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-4) var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-top: var(--focus-width) solid var(--explore-accent);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-heading);
  text-decoration: none;
  transition:
    background-color var(--motion),
    border-color var(--motion);
}

.explore-card__content {
  display: grid;
  gap: var(--space-1);
}

.explore-card__title {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}

.explore-card__description {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}

/* Footer links stay aligned even when a destination description wraps to another line. */
.explore-card__action {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: auto;
  padding-top: var(--space-1);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}

.explore-card:hover {
  border-color: var(--explore-accent);
  background: var(--bg-subtle);
  color: var(--fg-heading);
}

.explore-card:focus-visible,
.marketplace-feature__cta:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

@media (max-width: 1180px) {
  .welcome .marketplace-layout {
    grid-template-columns: minmax(0, 1fr) 300px;
  }

  .value-strip,
  .explore-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .value-strip__item + .value-strip__item {
    border-left: 0;
  }

  .value-strip__item:nth-child(even) {
    border-left: 1px solid var(--border-default);
  }

  .value-strip__item:nth-child(n + 3) {
    border-top: 1px solid var(--border-default);
  }
}

@media (min-width: 1024px) {
  /* The introductory panels share a row so their height follows the wrapped copy. */
  .welcome .welcome-main,
  .welcome .right-rail {
    display: grid;
    grid-row: span 2;
    grid-template-rows: subgrid;
    gap: var(--space-4);
  }

  .welcome .welcome-discovery,
  .welcome .activity-panel {
    align-self: start;
  }
}

@media (max-width: 1023px) {
  .welcome .marketplace-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  /* The stacked layout needs its own gap between the feature and discovery tiles. */
  .start-exploring {
    padding-top: var(--space-4);
  }
}

@media (max-width: 760px) {
  .marketplace-feature {
    grid-template-columns: minmax(0, 1fr);
  }

  .marketplace-feature__content {
    padding: var(--space-5);
  }

  .marketplace-feature__title {
    font-size: clamp(2rem, 8vw, 2.625rem);
  }

  .marketplace-feature__visual {
    min-height: 210px;
  }
}

@media (max-width: 540px) {
  .value-strip,
  .explore-grid,
  .welcome .right-rail {
    grid-template-columns: minmax(0, 1fr);
  }

  .value-strip__item + .value-strip__item,
  .value-strip__item:nth-child(even) {
    border-left: 0;
    border-top: 1px solid var(--border-default);
  }
}

/* The bundled hero uses its nighttime counterpart and retains the copy contrast overlay. */
:global(:root[data-theme='dark'] .welcome .hero--bundled-artwork) {
  background-image: url('../../assets/branding/heroes/hero-home-acme-dark.webp');
  --landing-hero-overlay: linear-gradient(
    90deg,
    color-mix(in srgb, var(--neutral-dark-950) 80%, transparent) 35%,
    transparent
  );
}

/* Intermediate screens reserve the hero width for its message and search controls. */
@media (max-width: 1180px) {
  :global(:root[data-theme='dark'] .welcome .hero-brand) {
    display: none;
  }
}

:global(:root[data-theme='dark'] .welcome) {
  --fg-heading: var(--neutral-dark-000);
}
</style>
