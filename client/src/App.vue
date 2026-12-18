<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useSession } from './composables/useSession';
import UnsavedChangesDialog from './components/shared/UnsavedChangesDialog.vue';
import { lazyComponent } from './components/shared/lazyComponent';
import AuthPage from './components/auth/AuthPage.vue';
import type { User } from './services/auth';
import { safeReturnRoute } from './services/applicationAccess';
import { onSignInRequested } from './services/accessState';

// The same shell and catalogue pages serve authenticated people and anonymous visitors.
const WelcomePage = lazyComponent(() => import('./components/application/WelcomePage.vue'));
const {
  user,
  configuration,
  loading,
  checkingSession,
  sessionUnavailable,
  sessionRejected,
  authenticationRequired,
  publicMode,
  registrationEnabled,
  canBrowse,
  loggingOut,
  logoutError,
  checkSession,
  authenticate,
  handleUpdatedUser,
  handleLogout,
  rememberDestination,
  saveSsoDestination,
  clearDestination,
} = useSession();
const unavailableDialog = ref<HTMLDialogElement | null>(null);
watch(unavailableDialog, (dialog) => dialog?.showModal());
// Close the native modal explicitly so the previously focused form control regains focus.
watch(sessionUnavailable, (locked) => {
  if (!locked) unavailableDialog.value?.close();
});
// A failed provider attempt must not redirect a later, unrelated sign-in.
const ssoFailed = new URLSearchParams(window.location.search).has('auth_error');
if (ssoFailed) clearDestination();
const authPageOpen = ref(ssoFailed);
const authPageMode = ref<'login' | 'register'>('login');
const contributionPrompt = ref(false);
const recoveryDialog = ref<HTMLDialogElement | null>(null);
const contributionDialog = ref<HTMLDialogElement | null>(null);
let returnFocus: HTMLElement | null = null;
let pendingRoute: string | undefined;

watch(
  authenticationRequired,
  (required) => {
    if (required)
      returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  },
  { flush: 'sync' },
);
watch(user, (account) => {
  // A verified account replaces anonymous sign-in prompts, including after a retry.
  if (account) {
    pendingRoute = undefined;
    contributionPrompt.value = false;
    authPageOpen.value = false;
  }
});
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
const stopSignInListener = onSignInRequested((route) => {
  if (user.value) return;
  pendingRoute = safeReturnRoute(route);
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  contributionPrompt.value = true;
});

onBeforeUnmount(stopSignInListener);

function openAuthentication(mode: 'login' | 'register' = 'login') {
  // Both entry points use the configured authentication screen and return destination.
  authPageMode.value = mode;
  rememberDestination(pendingRoute);
  pendingRoute = undefined;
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
  clearDestination();
}

function handleAuthenticated(authenticatedUser: User) {
  const resuming = authenticate(authenticatedUser);
  authPageMode.value = 'login';
  authPageOpen.value = false;
  if (resuming)
    void nextTick(() => {
      if (returnFocus?.isConnected) returnFocus.focus();
      returnFocus = null;
    });
  else returnFocus = null;
}
</script>

<template>
  <UnsavedChangesDialog />
  <!-- Routed pages own their main landmark; bootstrap states have no page shell yet. -->
  <div
    class="application-layout"
    :role="loading ? 'main' : undefined"
    :class="{
      'home-layout': canBrowse && !loading,
      'auth-layout': !loading && (!canBrowse || authPageOpen),
    }"
  >
    <p v-if="loading" aria-live="polite">Loading…</p>
    <dialog
      v-if="sessionUnavailable"
      ref="unavailableDialog"
      class="session-recovery application-layout"
      aria-labelledby="session-unavailable-title"
      @cancel.prevent
    >
      <section class="session-unavailable" role="main" aria-labelledby="session-unavailable-title">
        <h1 id="session-unavailable-title">Marketplace unavailable</h1>
        <p role="alert">
          We couldn't load your application configuration or session. Please retry.
        </p>
        <button type="button" autofocus :disabled="checkingSession" @click="checkSession()">
          {{ checkingSession ? 'Checking session…' : 'Retry session check' }}
        </button>
      </section>
    </dialog>
    <template v-if="!loading && configuration">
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
          :interrupted="sessionUnavailable"
          :session-expired="sessionRejected"
          :session-error="sessionRejected ? logoutError : undefined"
          :can-clear-session="publicMode && sessionRejected"
          :clearing-session="loggingOut"
          :registration-enabled="registrationEnabled"
          :initial-mode="authPageMode"
          @clear-session="handleLogout"
          @before-sso="saveSsoDestination"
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
        :interrupted="sessionUnavailable"
        session-expired
        in-recovery-dialog
        :registration-enabled="registrationEnabled"
        @before-sso="saveSsoDestination"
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
