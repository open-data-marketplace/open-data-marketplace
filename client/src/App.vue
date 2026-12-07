<script setup lang="ts">
import { refreshBranding } from './services/branding';
import UnsavedChangesDialog from './components/shared/UnsavedChangesDialog.vue';
import { setFavoritesAccount } from './services/dataProductActions';
import { lazyComponent } from './components/shared/lazyComponent';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AuthPage from './components/auth/AuthPage.vue';
import {
  ApiError,
  getOptionalSession,
  logout,
  onAuthenticationRequired,
  type User,
} from './services/auth';
import type { PublicConfiguration } from './services/generated/public_configuration';
import {
  getPublicConfiguration,
  publicDetailEndpoint,
  safeReturnRoute,
} from './services/applicationAccess';
import { onSignInRequested, setAnonymousVisitor } from './services/accessState';
import { setApplicationExperiences } from './services/experienceState';

// The same shell and catalogue pages serve authenticated people and anonymous visitors.
const WelcomePage = lazyComponent(() => import('./components/application/WelcomePage.vue'));
const user = ref<User | null>(null);
watch(() => user.value?.id ?? null, setFavoritesAccount, { immediate: true, flush: 'sync' });
const configuration = ref<PublicConfiguration | null>(null);
watch(configuration, (value) => setApplicationExperiences(value?.experiences), { flush: 'sync' });
const loading = ref(true);
const loggingOut = ref(false);
const logoutError = ref('');
const sessionUnavailable = ref(false);
const sessionRejected = ref(false);
const authenticationRequired = ref(false);
const authPageOpen = ref(false);
const authPageMode = ref<'login' | 'register'>('login');
const contributionPrompt = ref(false);
const recoveryDialog = ref<HTMLDialogElement | null>(null);
const contributionDialog = ref<HTMLDialogElement | null>(null);
const publicMode = computed(() => configuration.value?.access_mode === 'public');
const registrationEnabled = computed(() => configuration.value?.registration_enabled === true);
const canBrowse = computed(
  () => Boolean(user.value) || (publicMode.value && !sessionRejected.value),
);
let returnFocus: HTMLElement | null = null;
let pendingRoute: string | undefined;
let configTimer: ReturnType<typeof setInterval> | undefined;

watch(recoveryDialog, (dialog) => {
  // Reauthentication preserves the mounted authenticated page and its unsaved draft.
  dialog?.showModal();
  dialog?.querySelector<HTMLInputElement>('#username')?.focus();
});
watch(contributionDialog, (dialog) => {
  // Contribution prompts open only in response to an explicit protected action.
  dialog?.showModal();
  dialog?.querySelector<HTMLButtonElement>('button')?.focus();
});
const stopAuthenticationListener = onAuthenticationRequired(() => {
  if (!user.value || authenticationRequired.value) return;
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  rememberDestination();
  authenticationRequired.value = true;
});
const stopSignInListener = onSignInRequested((route) => {
  if (user.value) return;
  pendingRoute = safeReturnRoute(route);
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  contributionPrompt.value = true;
});

async function checkSession() {
  // Fetch authoritative configuration first; neither an outage nor invalid credentials imply public access.
  loading.value = true;
  sessionUnavailable.value = false;
  sessionRejected.value = false;
  try {
    configuration.value = await getPublicConfiguration();
    user.value = await getOptionalSession();
    setAnonymousVisitor(user.value === null && publicMode.value);
    if (new URLSearchParams(window.location.search).has('auth_error')) authPageOpen.value = true;
    if (user.value) restoreDestination(user.value);
    else if (!publicMode.value) rememberDestination();
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) {
      user.value = null;
      sessionRejected.value = true;
      authPageOpen.value = true;
      setAnonymousVisitor(false);
    } else sessionUnavailable.value = true;
  } finally {
    loading.value = false;
  }
}

async function refreshConfiguration() {
  void refreshBranding();
  // Recheck active deployments so a long-lived anonymous tab cannot retain a stale entry mode.
  try {
    configuration.value = await getPublicConfiguration();
    setAnonymousVisitor(!user.value && !sessionRejected.value && publicMode.value);
    if (!user.value && !publicMode.value) rememberDestination();
  } catch {
    sessionUnavailable.value = true;
  }
}
function onWindowFocus() {
  // Window events revalidate deployment settings without leaking a promise to the browser.
  void refreshConfiguration();
}
onMounted(() => {
  void checkSession();
  configTimer = setInterval(() => void refreshConfiguration(), 60000);
  window.addEventListener('focus', onWindowFocus);
  window.addEventListener('contributions-changed', onWindowFocus);
  window.addEventListener('storage', onWindowFocus);
});
onBeforeUnmount(() => {
  stopAuthenticationListener();
  stopSignInListener();
  if (configTimer) clearInterval(configTimer);
  window.removeEventListener('focus', onWindowFocus);
  window.removeEventListener('contributions-changed', onWindowFocus);
  window.removeEventListener('storage', onWindowFocus);
});

function rememberDestination() {
  // Only validated internal hashes survive an SSO round trip; storage never supplies a URL.
  const route = pendingRoute ?? safeReturnRoute(window.location.hash);
  if (route) sessionStorage.setItem('marketplace.auth.returnTo', route);
}
function restoreDestination(account: User, useStartPage = true) {
  const route =
    pendingRoute ?? safeReturnRoute(sessionStorage.getItem('marketplace.auth.returnTo'));
  sessionStorage.removeItem('marketplace.auth.returnTo');
  pendingRoute = undefined;
  // Explicit links and return destinations take precedence over a personal start page.
  if (route) window.history.replaceState(null, '', `/#${route}`);
  else if (
    useStartPage &&
    window.location.pathname === '/' &&
    !window.location.hash &&
    account.start_domain_id
  )
    window.history.replaceState(null, '', `/#domains/${account.start_domain_id}`);
}
function openAuthentication(mode: 'login' | 'register' = 'login') {
  // Both entry points use the configured authentication screen and return destination.
  authPageMode.value = mode;
  rememberDestination();
  contributionPrompt.value = false;
  authPageOpen.value = true;
}
function cancelPrompt() {
  contributionPrompt.value = false;
  pendingRoute = undefined;
  void nextTick(() => returnFocus?.isConnected && returnFocus.focus());
}
function continueBrowsing() {
  // Cancelling authentication does not resume an action or change the current public page.
  authPageOpen.value = false;
  pendingRoute = undefined;
  sessionStorage.removeItem('marketplace.auth.returnTo');
}

async function handleLogout() {
  // Do not clear a visible session until its server-side revocation succeeds.
  if (loggingOut.value) return;
  loggingOut.value = true;
  logoutError.value = '';
  const clearingExpiredSession = sessionRejected.value;
  try {
    await logout();
    loading.value = true;
    sessionStorage.removeItem('marketplace.auth.returnTo');
    pendingRoute = undefined;
    setAnonymousVisitor(publicMode.value);
    user.value = null;
    authenticationRequired.value = false;
    authPageOpen.value = false;
    sessionRejected.value = false;
    if (publicMode.value && clearingExpiredSession) {
      window.history.replaceState(null, '', '/#discover');
      return;
    }
    const route = safeReturnRoute(window.location.hash) ?? 'discover';
    const endpoint = publicDetailEndpoint(route);
    if (publicMode.value && endpoint) {
      try {
        const response = await fetch(`/api${endpoint}`, {
          credentials: 'same-origin',
          cache: 'no-store',
        });
        if (!response.ok) window.history.replaceState(null, '', '/#discover');
      } catch {
        // Session revocation succeeded; an unavailable public read returns to the safe home shell.
        window.history.replaceState(null, '', '/#discover');
      }
    } else if (
      publicMode.value &&
      /^(?:admin|users|requests|my-tasks|my-issues|saved|activity|data-use-contracts|ask-the-agent|data-management-maturity)/.test(
        route,
      )
    ) {
      window.history.replaceState(null, '', '/#discover');
    }
  } catch {
    logoutError.value = sessionRejected.value
      ? 'Your expired session could not be cleared. Please retry.'
      : 'Logout could not be confirmed. Please retry before leaving this device.';
  } finally {
    loading.value = false;
    loggingOut.value = false;
  }
}

function handleAuthenticated(authenticatedUser: User) {
  // Navigation may resume, but no favorite, comment, import or other mutation is automatically replayed.
  const resuming = authenticationRequired.value && user.value?.id === authenticatedUser.id;
  restoreDestination(authenticatedUser, !resuming);
  authPageMode.value = 'login';
  user.value = authenticatedUser;
  setAnonymousVisitor(false);
  sessionRejected.value = false;
  authenticationRequired.value = false;
  authPageOpen.value = false;
  logoutError.value = '';
  if (resuming)
    void nextTick(() => {
      if (returnFocus?.isConnected) returnFocus.focus();
      returnFocus = null;
    });
  else returnFocus = null;
}
function handleUpdatedUser(updated: User) {
  // Self-suspension leaves no anonymous fallback for a rejected authenticated account.
  if (user.value?.id === updated.id) {
    user.value = updated.is_disabled
      ? null
      : { start_domain_id: user.value.start_domain_id, ...updated };
    if (updated.is_disabled) sessionRejected.value = true;
  }
}
</script>

<template>
  <UnsavedChangesDialog />
  <!-- Routed pages own their main landmark; bootstrap states have no page shell yet. -->
  <div
    class="application-layout"
    :role="loading || sessionUnavailable ? 'main' : undefined"
    :class="{
      'home-layout': canBrowse && !loading,
      'auth-layout': !loading && (!canBrowse || authPageOpen),
    }"
  >
    <p v-if="loading" aria-live="polite">Loading…</p>
    <section
      v-else-if="sessionUnavailable"
      class="session-unavailable"
      aria-labelledby="session-unavailable-title"
    >
      <h1 id="session-unavailable-title">Marketplace unavailable</h1>
      <p role="alert">We couldn't load your application configuration or session. Please retry.</p>
      <button type="button" @click="checkSession">Retry session check</button>
    </section>
    <template v-else>
      <WelcomePage
        v-if="canBrowse"
        v-show="!authenticationRequired && !authPageOpen"
        :key="user?.id ?? 'anonymous'"
        :user="user ?? undefined"
        :public-mode="publicMode"
        :registration-enabled="registrationEnabled"
        :logging-out="loggingOut"
        :logout-error="logoutError"
        @signin="openAuthentication"
        @register="openAuthentication('register')"
        @logout="handleLogout"
        @updated="handleUpdatedUser"
      />
      <template v-if="!canBrowse || authPageOpen">
        <button
          v-if="publicMode && !sessionRejected"
          class="auth-return button button-secondary"
          type="button"
          @click="continueBrowsing"
        >
          Continue browsing
        </button>
        <AuthPage
          :session-expired="sessionRejected"
          :session-error="sessionRejected ? logoutError : undefined"
          :can-clear-session="publicMode && sessionRejected"
          :clearing-session="loggingOut"
          :registration-enabled="registrationEnabled"
          :initial-mode="authPageMode"
          @clear-session="handleLogout"
          @authenticated="handleAuthenticated"
        />
      </template>
    </template>
    <dialog
      v-if="authenticationRequired"
      ref="recoveryDialog"
      class="session-recovery"
      aria-labelledby="auth-title"
      @cancel.prevent
    >
      <AuthPage
        session-expired
        in-recovery-dialog
        :registration-enabled="registrationEnabled"
        @authenticated="handleAuthenticated"
      />
    </dialog>
    <dialog
      v-if="contributionPrompt"
      ref="contributionDialog"
      class="authentication-prompt"
      aria-labelledby="contribution-title"
      @cancel.prevent="cancelPrompt"
    >
      <h2 id="contribution-title">Sign in to contribute</h2>
      <p>
        You can explore public Marketplace content without an account. Sign in to add comments, save
        favorites or contribute information.
      </p>
      <div class="authentication-prompt__actions">
        <button class="button button-secondary" type="button" @click="cancelPrompt">Cancel</button
        ><button class="button" type="button" @click="openAuthentication()">
          {{ registrationEnabled ? 'Sign in / Register' : 'Sign in' }}
        </button>
      </div>
    </dialog>
  </div>
</template>

<style>
.session-recovery {
  position: fixed;
  inset: 0;
  width: 100%;
  max-width: none;
  height: 100%;
  max-height: none;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 0;
}

.session-unavailable {
  display: grid;
  align-self: center;
  justify-self: center;
  width: min(100%, var(--editor-form-max-width));
  gap: var(--space-4);
  padding: var(--space-5);
}

.session-unavailable button {
  color: var(--action-text);
}

:root {
  font-synthesis: none;
  text-rendering: optimizeLegibility;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

.application-layout,
main {
  display: grid;
  min-height: 100vh;
  padding: 1rem;
  box-sizing: border-box;
  place-items: center;
}

.application-layout.home-layout {
  padding: 0;
  place-items: stretch;
}

.application-layout.auth-layout {
  padding: 0;
  place-items: stretch;
}

button {
  min-height: 44px;
  padding: 0.6rem 1rem;
  border: 0;
  border-radius: 0.5rem;
  background: var(--action-bg);
  color: var(--action-text);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}

/* Keep fallback actions readable without overriding a component's own hover palette. */
button:where(:not([class]):hover:not(:disabled)) {
  background: var(--action-bg-hover);
  color: var(--action-text);
}

.ui-icon {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
}

button.link {
  padding: 0;
  background: none;
  color: var(--link-color);
  text-decoration: underline;
}
</style>

<style>
.auth-return {
  position: absolute;
  top: var(--space-4);
  right: var(--space-4);
  z-index: 5;
}
/* Keep public return navigation below the identity line in the existing compact login banner. */
@media (max-width: 760px) {
  .auth-return {
    top: calc(var(--space-10) + var(--space-1));
  }
}
.authentication-prompt {
  width: min(calc(100% - var(--space-8)), var(--tag-dialog-width));
  padding: var(--space-6);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}

.authentication-prompt__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}
</style>
