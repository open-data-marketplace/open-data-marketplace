<script setup lang="ts">
import sprite from '../../assets/marketplace-icons.svg?no-inline';

withDefaults(defineProps<{ bundles?: boolean; structured?: boolean }>(), { structured: true });
</script>

<template>
  <!-- Both request reviews explain minimization without promising an unsupported review route. -->
  <section class="data-minimization-banner" aria-label="Data minimization guidance">
    <div class="data-minimization-banner__primary">
      <span class="data-minimization-banner__shield"
        ><svg class="icon" viewBox="0 0 24 24" aria-hidden="true">
          <use :href="`${sprite}#shield`" /></svg
      ></span>
      <div>
        <h2>Request only the data you need</h2>
        <p v-if="structured">
          Include only the tables, columns, and rows your activity needs. Mask sensitive values
          where possible.
        </p>
        <p v-if="bundles">Include only the complete knowledge bundles your activity needs.</p>
        <p class="data-minimization-banner__benefit">
          A smaller request reduces the risk of data leakage and can help you get approval sooner.
        </p>
      </div>
    </div>
    <div class="data-minimization-banner__review">
      <svg class="icon" viewBox="0 0 24 24" aria-hidden="true">
        <use :href="`${sprite}#document`" />
      </svg>
      <div>
        <h2>How your request is reviewed</h2>
        <p v-if="bundles">
          Data Product Owners review each request. Including sensitive data or knowledge can raise
          the risk score.
        </p>
        <p v-else>
          Data Product Owners review each request. Including unmasked sensitive data can raise the
          risk score.
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.data-minimization-banner {
  --minimization-border: color-mix(
    in srgb,
    var(--data-product-publication-accent) 55%,
    var(--status-warning-bg)
  );

  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  overflow: hidden;
  border: var(--border-width) solid var(--minimization-border);
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--status-warning-bg) 35%, var(--bg-surface));
  color: var(--fg-primary);
}
.data-minimization-banner__primary,
.data-minimization-banner__review {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: start;
  gap: var(--space-4);
  padding: var(--space-4);
}
.data-minimization-banner__shield {
  display: grid;
  width: var(--space-8);
  height: var(--space-8);
  place-items: center;
  border-radius: var(--radius-card);
  background: color-mix(
    in srgb,
    var(--data-product-publication-accent) 12%,
    var(--status-warning-bg)
  );
}
.data-minimization-banner svg {
  width: var(--space-6);
  height: var(--space-6);
  color: var(--data-product-publication-accent);
}
.data-minimization-banner__review {
  border-inline-start: var(--border-width) solid var(--minimization-border);
  background: var(--status-warning-bg);
}
.data-minimization-banner h2 {
  margin: 0 0 var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
}
.data-minimization-banner p {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.data-minimization-banner p + p {
  margin-block-start: var(--space-1);
}
.data-minimization-banner__benefit {
  color: var(--fg-secondary);
}
@media (max-width: 900px) {
  .data-minimization-banner {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-minimization-banner__review {
    border-inline-start: 0;
    border-block-start: var(--border-width) solid var(--minimization-border);
  }
}
</style>
