<script setup lang="ts">
import { ArrowRight, Info } from '@lucide/vue';
import { settingsSections } from './settingsSections';
import type { SettingsSection } from './settingsSections';

// The overview provides orientation and shortcuts without changing any configuration.
const emit = defineEmits<{ select: [section: SettingsSection] }>();
const destinations = settingsSections.filter((section) => section.key !== 'overview');
</script>

<template>
  <section class="settings-overview" aria-labelledby="settings-overview-title">
    <header class="overview-intro">
      <span class="overview-icon"><Info aria-hidden="true" /></span>
      <div>
        <p class="overview-eyebrow">Settings — Overview</p>
        <h3 id="settings-overview-title">Welcome to Settings</h3>
        <p>
          Manage agent and application access, monitor services and understand Marketplace activity.
          Choose a section to get started.
        </p>
      </div>
    </header>
    <div class="overview-directory" role="group" aria-label="Settings sections">
      <article v-for="section in destinations" :key="section.key" class="overview-card">
        <span class="overview-icon"><component :is="section.icon" aria-hidden="true" /></span>
        <div class="overview-description">
          <h4>
            <button
              type="button"
              class="overview-link"
              :aria-describedby="`overview-description-${section.key}`"
              @click="emit('select', section.key)"
            >
              {{ section.label }}<ArrowRight aria-hidden="true" />
            </button>
          </h4>
          <p :id="`overview-description-${section.key}`">{{ section.description }}</p>
        </div>
      </article>
    </div>
    <p class="overview-note">
      Each section has its own controls. Browsing the overview, statistics or logs does not change
      your configuration.
    </p>
  </section>
</template>

<style scoped>
/* Use the reference's welcome directory with Marketplace surfaces, controls and theme tokens. */
h3,
h4,
p {
  margin: 0;
}
.overview-intro {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
}
.overview-intro h3 {
  margin-block: var(--space-1) var(--space-2);
  font-size: var(--font-size-section-title);
}
.overview-intro p,
.overview-description p {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  color: var(--fg-secondary);
}
.overview-intro .overview-eyebrow {
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.overview-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.overview-directory {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
.overview-card {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.overview-card:hover {
  background: var(--bg-hover);
  border-color: var(--link-color);
}
.overview-description {
  flex: 1;
  min-width: 0;
}
.overview-description p {
  margin-top: var(--space-2);
}
.overview-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-semibold);
  text-align: left;
  cursor: pointer;
}
.overview-link::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: var(--radius-card);
}
.overview-link:focus-visible {
  outline: none;
}
.overview-link:focus-visible::after {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.overview-link svg {
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--link-color);
}
.overview-note {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
@media (width <= 1000px) {
  .overview-directory {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (width <= 450px) {
  .overview-intro {
    padding: var(--space-4);
    gap: var(--space-3);
  }
  .overview-intro h3 {
    font-size: var(--font-size-card-title);
  }
  .overview-intro > .overview-icon {
    display: none;
  }
}
</style>
