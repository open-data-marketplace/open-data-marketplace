<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ArrowRight } from '@lucide/vue';
import { lazyComponent } from '../shared/lazyComponent';
import { listTags, type Tag } from '../../services/tags';
import type { User } from '../../services/auth';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import TagPill from './TagPill.vue';

const ManageTagsDialog = lazyComponent(() => import('./ManageTagsDialog.vue'));
const managingTags = ref(false);
defineProps<{ currentUser?: User }>();

const tags = ref<Tag[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const pageSize = 20;
let controller: AbortController | undefined;

async function load(page = 1) {
  // Browse active shared labels without exposing administrator definition controls.
  controller?.abort();
  controller = new AbortController();
  const request = controller;
  offset.value = (page - 1) * pageSize;
  loading.value = true;
  error.value = '';
  try {
    const result = await listTags(
      { isActive: true, offset: offset.value, limit: pageSize },
      request.signal,
    );
    if (!request.signal.aborted) {
      tags.value = result.items;
      total.value = result.total;
    }
  } catch (caught) {
    if (!request.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Tags could not be loaded.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}

onMounted(() => load());
onBeforeUnmount(() => controller?.abort());
</script>

<template>
  <MarketplacePage
    as="section"
    class="tags-overview"
    hero-family="tag"
    background="image"
    title-id="tags-overview-title"
    hero-class="tags-overview__hero"
    breadcrumb-route="tags"
    title="Tags"
    description="Explore shared labels and discover related content across Marketplace."
    action-scope="page"
    show-brand-statement
  >
    <template v-if="currentUser?.role === 'admin'" #actions>
      <button type="button" class="button button-secondary" @click="managingTags = true">
        Manage tags
      </button>
    </template>

    <div class="tags-overview__content">
      <p class="tags-overview__caption">
        Tags connect related catalogue content across Data Domains. Select a Tag to explore its
        tagged content.
      </p>
      <p v-if="loading" role="status">Loading tags…</p>
      <p v-else-if="error" role="alert" class="tags-overview__error">
        {{ error }}
        <button type="button" class="tags-overview__retry" @click="load(offset / pageSize + 1)">
          Retry tags
        </button>
      </p>
      <p v-else-if="!tags.length" role="status">No active tags are available.</p>
      <template v-else>
        <div class="tags-overview__grid">
          <a
            v-for="tag in tags"
            :key="tag.id"
            class="tags-overview__card"
            :href="`#tags/${tag.id}`"
          >
            <div class="tags-overview__heading">
              <h2>{{ tag.name }}</h2>
              <TagPill :tag="tag" />
            </div>
            <p>{{ tag.description || 'Explore catalogue content connected by this Tag.' }}</p>
            <div class="tags-overview__footer">
              <strong>Explore tagged content</strong>
              <ArrowRight aria-hidden="true" />
            </div>
          </a>
        </div>
        <TechnicalMetadataPagination
          v-if="total > pageSize"
          :offset="offset"
          :count="tags.length"
          :total="total"
          :page-size="pageSize"
          singular="tag"
          plural="tags"
          :loading="loading"
          @page="load"
        />
      </template>
      <p class="tags-overview__caption">
        Tags do not change ownership, publish records or grant access to data. A Tag’s colour is a
        visual aid, not a confidentiality classification.
      </p>
    </div></MarketplacePage
  >
  <ManageTagsDialog v-if="managingTags" @close="managingTags = false" />
</template>

<style scoped>
.tags-overview__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.tags-overview__content {
  padding-bottom: var(--space-8);
}
.tags-overview__caption {
  margin: 0 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.tags-overview__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin-block: var(--space-5);
}
.tags-overview__card {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  text-decoration: none;
  color: var(--fg-primary);
  overflow-wrap: anywhere;
}
.tags-overview__card:hover {
  background: var(--bg-hover);
  border-color: var(--link-color);
}
.tags-overview__card:focus-visible,
.tags-overview__retry:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.tags-overview__heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}
.tags-overview__heading h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.tags-overview__card p {
  margin: 0;
  color: var(--fg-secondary);
}
.tags-overview__footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-3);
  font-size: var(--font-size-caption);
  color: var(--link-color);
}
.tags-overview__footer svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
}
.tags-overview__error {
  color: var(--status-danger);
}
.tags-overview__retry {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.tags-overview__retry:hover {
  text-decoration: underline;
}
@media (max-width: 640px) {
  .tags-overview__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
