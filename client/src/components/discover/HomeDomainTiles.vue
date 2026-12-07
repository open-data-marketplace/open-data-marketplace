<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import { computed, onMounted, ref } from 'vue';
import { listDomains, type Domain } from '../../services/domains';

const emit = defineEmits<{ select: [domain: Domain] }>();
const domains = ref<Domain[]>([]);
const loading = ref(true);
const error = ref('');
const search = ref('');
const filteredDomains = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return domains.value.filter((domain) =>
    `${domain.name} ${domain.description}`.toLocaleLowerCase().includes(query),
  );
});

async function loadDomains() {
  loading.value = true;
  error.value = '';
  try {
    domains.value = await listDomains();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load domains.';
  } finally {
    loading.value = false;
  }
}

onMounted(loadDomains);
</script>

<template>
  <section class="home-domains" aria-label="Domains" :aria-busy="loading">
    <div class="search-band">
      <label class="search-field" for="domain-search">
        <MarketplaceIcon class="ui-icon" name="search" />
        <span class="sr-only">Search domains</span>
        <input
          id="domain-search"
          v-model="search"
          type="search"
          placeholder="Search domains"
          :disabled="loading"
        />
        <span class="search-scope">Domains</span>
      </label>
    </div>
    <div class="domain-section">
      <header class="section-heading">
        <h2>Domains</h2>
        <span v-if="!loading && !error" class="result-count" aria-live="polite"
          >{{ filteredDomains.length }}
          {{ filteredDomains.length === 1 ? 'domain' : 'domains' }}</span
        >
      </header>
      <p v-if="loading" role="status">Loading domains...</p>
      <div v-else-if="error">
        <p role="alert">
          {{ error }}
        </p>
        <button type="button" @click="loadDomains">Retry</button>
      </div>
      <p v-else-if="!domains.length">No domains exist.</p>
      <div v-else-if="!filteredDomains.length" class="no-results">
        <p>No matching domains.</p>
        <button type="button" @click="search = ''">Clear search</button>
      </div>
      <div v-else class="domain-grid">
        <article v-for="domain in filteredDomains" :key="domain.id" class="domain-tile">
          <div class="tile-top">
            <span class="domain-symbol"
              ><EntityIcon entity-type="data_domain" size="lg" class="ui-icon"
            /></span>
            <MarketplaceIcon class="ui-icon tile-arrow" name="arrow" />
          </div>
          <h3>
            <button
              type="button"
              :aria-label="`Open ${domain.name}`"
              @click="emit('select', domain)"
            >
              {{ domain.name }}
            </button>
          </h3>
          <p>{{ domain.description }}</p>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.search-band {
  padding: 0 3rem 2.5rem;
  border-bottom: 1px solid var(--border-default);
  background: var(--bg-surface);
}

.search-field {
  display: flex;
  align-items: center;
  gap: 1rem;
  max-width: 48rem;
  min-height: 56px;
  padding: 0 1.25rem;
  border: 1px solid var(--border-default);
  border-radius: 0.5rem;
  background: var(--bg-canvas);
}

.search-field:focus-within {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

input {
  width: 100%;
  min-width: 0;
  padding: 0.75rem 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
}

.search-scope {
  padding-left: 1rem;
  border-left: 1px solid var(--border-default);
  color: var(--fg-secondary);
  font-size: 0.875rem;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}

.domain-section {
  padding: 2rem 3rem 3rem;
}

.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  margin-bottom: 1.5rem;
}

.section-heading h2 {
  margin: 0;
  font-size: 1.5rem;
  color: var(--fg-heading);
}

.result-count {
  color: var(--fg-secondary);
  font-size: 0.875rem;
}

.domain-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1.5rem;
}

.domain-tile {
  position: relative;
  min-width: 0;
  box-sizing: border-box;
  min-height: 204px;
  padding: 1.5rem;
  border: 1px solid var(--border-default);
  border-radius: 0.5rem;
  background: var(--bg-surface);
  overflow-wrap: anywhere;
  transition:
    border-color 150ms ease,
    background-color 150ms ease;
}

.tile-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 1.25rem;
}

.domain-symbol {
  display: grid;
  width: 44px;
  height: 44px;
  border-radius: 0.5rem;
  background: var(--bg-subtle);
  place-items: center;
}

.tile-arrow {
  opacity: 0.65;
  transition: transform 150ms ease;
}

.domain-tile:hover .tile-arrow {
  transform: translate(3px, -3px);
}

.domain-tile button {
  padding: 0;
  border-radius: 0;
  background: transparent;
  font: inherit;
  text-align: left;
  color: var(--fg-heading);
}

.domain-tile button:hover:not(:disabled) {
  background: transparent;
}

.domain-tile button::after {
  position: absolute;
  inset: 0;
  border-radius: 0.5rem;
  content: '';
}

.domain-tile:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.domain-tile:hover {
  border-color: var(--action-bg);
  background: var(--bg-subtle);
}

h3 {
  margin: 0 0 0.5rem;
  font-size: 1.125rem;
  font-weight: 600;
}

.domain-tile p {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.5;
  white-space: pre-wrap;
  color: var(--fg-secondary);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}

@media (max-width: 1100px) {
  .domain-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 700px) {
  .search-band {
    padding: 0 1.25rem 1.5rem;
  }
  .domain-section {
    padding: 1.5rem 1.25rem;
  }
  .domain-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
  }
  .search-scope {
    display: none;
  }
  .domain-tile p {
    font-size: 1rem;
  }
}

@media (prefers-reduced-motion: reduce) {
  .domain-tile,
  .tile-arrow {
    transition: none;
  }
  .domain-tile:hover .tile-arrow {
    transform: none;
  }
}
</style>
