<script setup lang="ts">
import { applicationIdentityName } from '../../services/branding';
import { useId } from 'vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import marketplaceFeatureImage from '../../assets/branding/heroes/sign-in-blue.webp';

defineProps<{ registrationEnabled?: boolean }>();
const emit = defineEmits<{ signin: []; register: [] }>();
const leafIllustrationId = useId();
</script>

<template>
  <div class="authentication-required">
    <section class="authentication-required__hero" aria-labelledby="authentication-required-title">
      <div class="authentication-required__inner app-container">
        <div class="authentication-required__content">
          <p class="authentication-required__eyebrow">
            {{ applicationIdentityName?.toUpperCase() }}
          </p>
          <h1 id="authentication-required-title">Sign in to continue</h1>
          <p class="authentication-required__description">
            Access the Marketplace to discover and reuse governed data products, collaborate with
            colleagues and create value for our customers, colleagues and society.
          </p>
          <button
            class="button button-primary authentication-required__sign-in"
            type="button"
            @click="emit('signin')"
          >
            <MarketplaceIcon name="user" aria-hidden="true" />
            <span>Sign in</span>
            <MarketplaceIcon name="arrow" aria-hidden="true" />
          </button>
          <p v-if="registrationEnabled !== false" class="authentication-required__register">
            Don’t have an account?
            <button type="button" @click="emit('register')">Register</button>
          </p>
        </div>

        <div class="authentication-required__visual" aria-hidden="true">
          <svg
            class="authentication-required__leaf"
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
                <stop offset="0" stop-color="var(--brand-motif)" stop-opacity="0.42" />
                <stop offset="0.32" stop-color="var(--brand-light)" stop-opacity="0.78" />
                <stop offset="0.68" stop-color="var(--neutral-050)" stop-opacity="0.94" />
                <stop offset="1" stop-color="var(--brand-motif)" stop-opacity="0.18" />
              </linearGradient>
            </defs>
            <path
              d="M142 236C190 198 246 146 277 113C287 93 295 76 302 64C343 50 388 57 442 51C421 84 412 119 388 145C346 188 272 226 142 236Z"
              :fill="`url(#${leafIllustrationId}-fold)`"
            />
            <image
              :href="marketplaceFeatureImage"
              x="12"
              y="16"
              width="292"
              height="270"
              preserveAspectRatio="xMidYMid slice"
              :clip-path="`url(#${leafIllustrationId}-photo)`"
            />
          </svg>
          <div class="authentication-required__brand-message">
            <p>Trusted data<br />for a brighter<br />tomorrow</p>
            <span></span>
          </div>
        </div>
      </div>
    </section>

    <section class="authentication-required__benefits" aria-label="Marketplace benefits">
      <div class="authentication-required__benefits-inner app-container">
        <article class="authentication-required__benefit">
          <span class="authentication-required__benefit-icon">
            <MarketplaceIcon name="shield" />
          </span>
          <div>
            <h2>Secure access</h2>
            <p>Your data, protected</p>
          </div>
        </article>
        <article class="authentication-required__benefit">
          <span class="authentication-required__benefit-icon">
            <MarketplaceIcon name="users" />
          </span>
          <div>
            <h2>Personalised experience</h2>
            <p>Get the right content for you</p>
          </div>
        </article>
        <article class="authentication-required__benefit">
          <span class="authentication-required__benefit-icon">
            <MarketplaceIcon name="leaf" />
          </span>
          <div>
            <h2>Unlock value</h2>
            <p>Discover, share and reuse data</p>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.authentication-required__hero {
  min-height: 620px;
  overflow: hidden;
  background: linear-gradient(
    105deg,
    var(--bg-surface) 0%,
    color-mix(in srgb, var(--bg-surface) 98%, var(--brand-light)) 52%,
    color-mix(in srgb, var(--bg-surface) 92%, var(--brand-light)) 100%
  );
}

.authentication-required__inner {
  display: grid;
  min-height: inherit;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
  align-items: center;
  gap: var(--space-5);
}

.authentication-required__content {
  position: relative;
  z-index: 1;
  padding-block: var(--space-8);
}

.authentication-required__eyebrow {
  margin: 0;
  color: var(--brand-text);
  font-size: var(--font-size-small);
  font-weight: 700;
  letter-spacing: 0.14em;
}

.authentication-required__content h1 {
  max-width: 660px;
  margin: var(--space-4) 0 var(--space-4);
  color: var(--fg-heading);
  font-size: clamp(2.5rem, 4vw, 4.1rem);
  font-weight: 700;
  line-height: 1.06;
  letter-spacing: -0.035em;
}

.authentication-required__description {
  max-width: 58ch;
  margin: 0 0 var(--space-5);
  color: var(--fg-secondary);
  font-size: clamp(1.05rem, 1.4vw, 1.2rem);
  line-height: 1.6;
}

.authentication-required__sign-in {
  min-height: 58px;
  gap: var(--space-3);
  padding-inline: var(--space-5);
  border-radius: var(--radius-md);
  font-size: var(--font-size-body);
}

.authentication-required__sign-in .icon {
  width: var(--entity-icon-md);
  height: var(--entity-icon-md);
}

.authentication-required__sign-in:focus-visible,
.authentication-required__register button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.authentication-required__register {
  margin: var(--space-4) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

.authentication-required__register button {
  min-height: auto;
  padding: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}

.authentication-required__register button:hover {
  background: transparent;
  color: var(--link-hover);
  text-decoration: underline;
}

.authentication-required__visual {
  position: relative;
  align-self: stretch;
  min-height: 540px;
  overflow: hidden;
}

.authentication-required__leaf {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.authentication-required__brand-message {
  position: absolute;
  top: 17%;
  right: 4%;
  color: var(--fg-heading);
}

.authentication-required__brand-message p {
  margin: 0;
  font-size: clamp(1.15rem, 1.8vw, 1.45rem);
  font-weight: 600;
  line-height: 1.3;
}

.authentication-required__brand-message span {
  display: block;
  width: 2.5rem;
  height: 3px;
  margin-top: var(--space-3);
  background: var(--brand-motif);
}

.authentication-required__benefits {
  border-top: var(--border-width) solid var(--border-subtle);
  background: var(--bg-surface);
}

.authentication-required__benefits-inner {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding-block: var(--space-8);
}

.authentication-required__benefit {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-4);
  padding-inline: var(--space-6);
}

.authentication-required__benefit:first-child {
  padding-left: 0;
}

.authentication-required__benefit:last-child {
  padding-right: 0;
}

.authentication-required__benefit + .authentication-required__benefit {
  border-left: var(--border-width) solid var(--border-default);
}

.authentication-required__benefit-icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  flex: 0 0 var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--brand-soft) 72%, var(--bg-surface));
  color: var(--brand-text);
}

.authentication-required__benefit-icon .icon {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}

.authentication-required__benefit h2 {
  margin: 0 0 var(--space-1);
  color: var(--fg-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-card-title);
}

.authentication-required__benefit p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

@media (max-width: 1024px) {
  .authentication-required__content h1 {
    font-size: clamp(2.4rem, 4.2vw, 3.5rem);
  }

  .authentication-required__benefit {
    gap: var(--space-3);
    padding-inline: var(--space-4);
  }
}

@media (max-width: 900px) {
  .authentication-required__hero {
    min-height: auto;
  }

  .authentication-required__inner {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }

  .authentication-required__content {
    padding-block: var(--space-8) var(--space-6);
  }

  .authentication-required__content h1 {
    max-width: 16ch;
    font-size: clamp(2.8rem, 6vw, 3.7rem);
  }

  .authentication-required__visual {
    min-height: 320px;
  }

  .authentication-required__brand-message {
    right: 8%;
  }

  .authentication-required__benefits-inner {
    grid-template-columns: minmax(0, 1fr);
    padding-block: var(--space-2) var(--space-4);
  }

  .authentication-required__benefit {
    padding: var(--space-4) 0;
  }

  .authentication-required__benefit + .authentication-required__benefit {
    border-top: var(--border-width) solid var(--border-default);
    border-left: 0;
  }
}

@media (max-width: 480px) {
  .authentication-required__content {
    padding-block: var(--space-7) var(--space-6);
  }

  .authentication-required__content h1 {
    font-size: clamp(2.35rem, 11vw, 3.1rem);
  }

  .authentication-required__visual {
    display: none;
  }

  .authentication-required__sign-in {
    justify-content: center;
    width: 100%;
  }

  .authentication-required__benefits-inner {
    padding-block: var(--space-2) var(--space-4);
  }
}

@media (prefers-reduced-motion: reduce) {
  .authentication-required__sign-in {
    transition: none;
  }
}
</style>
