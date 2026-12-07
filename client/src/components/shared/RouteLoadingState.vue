<script setup lang="ts">
import { Lightbulb } from '@lucide/vue';
import AsyncContentState from './AsyncContentState.vue';

defineProps<{ failed: boolean }>();
defineEmits<{ reload: [] }>();
</script>

<template>
  <AsyncContentState v-if="failed" :failed="failed" @reload="$emit('reload')" />
  <section
    v-else
    class="route-loading"
    role="status"
    aria-live="polite"
    aria-busy="true"
    aria-label="Loading your content"
  >
    <div class="route-loading__composition">
      <svg
        class="route-loading__illustration"
        viewBox="0 0 360 240"
        aria-hidden="true"
        focusable="false"
      >
        <ellipse class="illustration__glow" cx="180" cy="122" rx="133" ry="91" />
        <path
          class="illustration__shape"
          d="M66 97c14-39 43-58 79-60 47-3 64 27 104 27 30 0 55 21 57 49 2 35-22 62-59 68-46 7-59 27-103 13-29-9-81-23-89-54-4-15 1-31 11-43Z"
        />
        <circle class="illustration__dot illustration__dot--large" cx="318" cy="91" r="10" />
        <circle class="illustration__dot illustration__dot--small" cx="43" cy="166" r="7" />
        <rect class="illustration__window-shadow" x="75" y="60" width="210" height="150" rx="11" />
        <rect class="illustration__window" x="70" y="54" width="220" height="153" rx="11" />
        <path
          class="illustration__window-header"
          d="M81 54h198a11 11 0 0 1 11 11v21H70V65a11 11 0 0 1 11-11Z"
        />
        <circle class="illustration__control" cx="87" cy="70" r="4" />
        <circle class="illustration__control" cx="101" cy="70" r="4" />
        <circle class="illustration__control" cx="115" cy="70" r="4" />
        <rect class="illustration__placeholder" x="85" y="101" width="105" height="9" rx="4.5" />
        <rect class="illustration__placeholder" x="85" y="117" width="77" height="8" rx="4" />
        <g class="illustration__tile">
          <rect x="83" y="139" width="58" height="54" rx="8" />
          <path class="illustration__chart" d="M99 177v-7m9 7v-15m9 15v-22" />
        </g>
        <g class="illustration__tile">
          <rect x="151" y="139" width="58" height="54" rx="8" />
          <ellipse class="illustration__database" cx="180" cy="157" rx="12" ry="5" />
          <path class="illustration__database" d="M168 157v15c0 3 5 6 12 6s12-3 12-6v-15" />
          <path
            class="illustration__database-line"
            d="M168 164c0 3 5 6 12 6s12-3 12-6m-24 7c0 3 5 6 12 6s12-3 12-6"
          />
        </g>
        <g class="illustration__tile">
          <rect x="219" y="139" width="58" height="54" rx="8" />
          <rect class="illustration__document" x="236" y="151" width="24" height="29" rx="3" />
          <path class="illustration__document-line" d="M242 159h12m-12 6h12m-12 6h9" />
        </g>
      </svg>

      <h1 class="route-loading__title">Loading your content</h1>
      <p class="route-loading__description">
        Just a moment — we’re fetching the latest data for you.
      </p>

      <div
        class="route-loading__progress"
        role="progressbar"
        aria-label="Loading your content"
        aria-valuetext="Loading"
      >
        <span class="route-loading__progress-indicator" />
      </div>

      <p class="route-loading__tip">
        <Lightbulb class="route-loading__tip-icon" aria-hidden="true" />
        <span>
          <strong>Tip:</strong> You can explore data products, use cases and more while we load.
        </span>
      </p>
    </div>
  </section>
</template>

<style scoped>
.route-loading {
  display: grid;
  min-height: calc(100vh - var(--app-header-height));
  box-sizing: border-box;
  place-items: center;
  padding: var(--space-6) var(--space-5) calc(var(--space-10) + var(--space-8));
  background:
    radial-gradient(
      ellipse at 50% 45%,
      color-mix(in srgb, var(--brand-soft) 38%, transparent),
      transparent 68%
    ),
    var(--bg-canvas);
  color: var(--fg-primary);
}

.route-loading__composition {
  display: flex;
  width: min(100%, 36rem);
  flex-direction: column;
  align-items: center;
  text-align: center;
}

.route-loading__illustration {
  display: block;
  width: min(22.5rem, 88vw);
  height: auto;
  margin-bottom: var(--space-5);
  overflow: visible;
}

.illustration__glow {
  fill: color-mix(in srgb, var(--brand-soft) 54%, transparent);
}

.illustration__shape {
  fill: color-mix(in srgb, var(--brand-light) 50%, transparent);
}

.illustration__dot {
  fill: color-mix(in srgb, var(--brand-orange) 34%, white);
}

.illustration__dot--small {
  opacity: 0.72;
}

.illustration__window-shadow {
  fill: color-mix(in srgb, var(--fg-heading) 8%, transparent);
  filter: blur(5px);
}

.illustration__window {
  fill: var(--bg-surface);
  stroke: color-mix(in srgb, var(--border-subtle) 72%, transparent);
  stroke-width: 1;
}

.illustration__window-header {
  fill: color-mix(in srgb, var(--brand-orange) 22%, var(--bg-surface));
}

.illustration__control {
  fill: var(--bg-surface);
  opacity: 0.92;
}

.illustration__placeholder {
  fill: var(--fg-muted);
  opacity: 0.18;
}

.illustration__tile rect:first-child {
  fill: color-mix(in srgb, var(--bg-surface) 90%, var(--bg-canvas));
  filter: drop-shadow(0 3px 5px color-mix(in srgb, var(--fg-heading) 8%, transparent));
}

.illustration__chart {
  fill: none;
  stroke: color-mix(in srgb, var(--brand-orange) 58%, white);
  stroke-linecap: round;
  stroke-width: 6;
}

.illustration__database,
.illustration__document {
  fill: color-mix(in srgb, var(--brand-orange) 35%, white);
}

.illustration__database-line,
.illustration__document-line {
  fill: none;
  stroke: color-mix(in srgb, var(--bg-surface) 86%, var(--brand-orange));
  stroke-linecap: round;
  stroke-width: 2;
}

.route-loading__title {
  margin: 0;
  color: var(--fg-heading);
  font-size: clamp(2rem, 4vw, 2.75rem);
  font-weight: var(--font-weight-semibold);
  line-height: 1.2;
}

.route-loading__description {
  margin: var(--space-2) 0 0;
  color: var(--fg-muted);
  font-size: clamp(1rem, 2vw, 1.375rem);
  line-height: var(--line-height-body);
}

.route-loading__progress {
  position: relative;
  width: min(28.125rem, 82vw);
  height: 8px;
  margin-top: var(--space-7);
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--border-default) 48%, var(--bg-surface));
}

.route-loading__progress-indicator {
  position: absolute;
  inset: 0 auto 0 0;
  width: 34%;
  border-radius: inherit;
  background: var(--brand-orange);
  animation: route-loading-progress 2.2s cubic-bezier(0.45, 0, 0.55, 1) infinite alternate;
}

.route-loading__tip {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  gap: var(--space-2);
  margin: var(--space-6) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  text-align: left;
}

.route-loading__tip strong {
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
}

.route-loading__tip-icon {
  width: 1.25rem;
  height: 1.25rem;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--fg-secondary);
  stroke-width: 1.7;
}

@keyframes route-loading-progress {
  from {
    transform: translateX(0);
  }

  to {
    transform: translateX(190%);
  }
}

@media (max-width: 600px) {
  .route-loading {
    padding: var(--space-5) var(--space-4) var(--space-7);
  }

  .route-loading__illustration {
    width: min(19rem, 84vw);
    margin-bottom: var(--space-3);
  }

  .route-loading__title {
    font-size: clamp(1.75rem, 8vw, 2rem);
  }

  .route-loading__description {
    max-width: 34ch;
  }

  .route-loading__progress {
    margin-top: var(--space-5);
  }

  .route-loading__tip {
    max-width: 34rem;
    margin-top: var(--space-5);
  }
}

@media (prefers-reduced-motion: reduce) {
  .route-loading__progress-indicator {
    animation: none;
    transform: none;
  }
}

@supports (height: 100dvh) {
  .route-loading {
    min-height: calc(100dvh - var(--app-header-height));
  }
}
</style>
