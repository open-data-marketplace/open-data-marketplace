<script setup lang="ts">
import { ArrowLeft, LifeBuoy, RotateCw, SearchX } from '@lucide/vue';
import AppBreadcrumb from './AppBreadcrumb.vue';
import MarketplacePageContainer from './MarketplacePageContainer.vue';

// The shell owns navigation, support and retries; this state never guesses destinations or permissions.
defineProps<{ retryable?: boolean; showSupport?: boolean }>();
const emit = defineEmits<{ catalogue: []; retry: []; support: [] }>();
</script>

<template>
  <MarketplacePageContainer class="not-found-page">
    <AppBreadcrumb
      home-label="Marketplace"
      home-to="#products"
      :items="[{ label: 'Not found' }]"
      @navigate="
        (_, event) => {
          event.preventDefault();
          emit('catalogue');
        }
      "
    />
    <div class="not-found-page__stage">
      <section class="not-found-card" aria-labelledby="not-found-title">
        <div class="not-found-card__illustration" aria-hidden="true">
          <SearchX />
        </div>
        <h1 id="not-found-title">We couldn't find this page</h1>
        <p class="not-found-card__description">
          The page or item you're looking for doesn't exist or may have been removed.
        </p>
        <div class="not-found-card__actions">
          <button class="button button-primary" type="button" @click="emit('catalogue')">
            <ArrowLeft aria-hidden="true" />
            Back to catalogue
          </button>
          <button
            v-if="retryable"
            class="button button-secondary"
            type="button"
            @click="emit('retry')"
          >
            <RotateCw aria-hidden="true" />
            Try again
          </button>
        </div>
        <div v-if="showSupport" class="not-found-card__support">
          <LifeBuoy aria-hidden="true" />
          <p>
            Still having trouble?
            <button type="button" class="not-found-card__support-link" @click="emit('support')">
              Contact support
            </button>
          </p>
        </div>
      </section>
    </div>
  </MarketplacePageContainer>
</template>

<style scoped>
.not-found-page {
  padding-block: var(--space-5);
}

.not-found-page__stage {
  display: grid;
  min-block-size: calc(
    100svh - var(--upper-compact-min-height) - var(--breadcrumb-height) - var(--space-10)
  );
  padding-block: var(--space-6) var(--space-8);
  place-items: center;
}

.not-found-card {
  width: 100%;
  max-width: calc(var(--space-10) * 8);
  padding: var(--space-8);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  text-align: center;
}

.not-found-card__illustration {
  display: grid;
  width: calc(var(--space-8) * 2);
  height: calc(var(--space-8) * 2);
  margin: 0 auto var(--space-6);
  place-items: center;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--bg-surface) 88%, var(--brand-orange));
  color: var(--brand-navigation-text);
}

.not-found-card__illustration svg {
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
}

.not-found-card h1 {
  margin: 0 0 var(--space-4);
  color: var(--fg-heading);
  font-size: var(--font-size-page-title);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}

.not-found-card__description {
  margin: 0 auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

.not-found-card__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-3);
  margin-top: var(--space-6);
}

.not-found-card__actions .button-primary {
  --action-bg: var(--brand-action);
  --action-bg-hover: var(--brand-action-hover);
  --action-bg-active: var(--brand-action-active);
  --action-text: var(--neutral-000);
}

.not-found-card__actions svg,
.not-found-card__support > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}

.not-found-card__support {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding-top: var(--space-5);
  border-top: var(--border-width) solid var(--border-subtle);
  margin-top: var(--space-6);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}

.not-found-card__support p {
  margin: 0;
}

.not-found-card__support-link {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-weight: var(--font-weight-semibold);
}

.not-found-card__support-link:hover {
  background: transparent;
  color: var(--link-hover);
  text-decoration: underline;
}

.not-found-card button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

@media (max-width: 600px) {
  .not-found-card {
    padding: var(--space-6);
  }

  .not-found-card__actions {
    flex-direction: column;
  }
}
</style>
