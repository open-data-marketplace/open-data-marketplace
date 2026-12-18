<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import { getAuthProviders, login, register, type User } from '../../services/auth';
import type { AuthProviders } from '../../services/generated/auth_providers';
import microsoftLogo from '../../assets/branding/logos/microsoft.svg';
import {
  branding,
  assetUrl,
  fallbackLogo,
  applicationIdentityName,
  applicationDisplayName,
} from '../../services/branding';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const emit = defineEmits<{ authenticated: [user: User]; clearSession: []; beforeSso: [] }>();
const props = defineProps<{
  interrupted?: boolean;
  sessionExpired?: boolean;
  inRecoveryDialog?: boolean;
  sessionError?: string;
  canClearSession?: boolean;
  clearingSession?: boolean;
  registrationEnabled?: boolean;
  initialMode?: 'login' | 'register';
}>();

const localUsername = ref<HTMLInputElement | null>(null);
const ssoButton = ref<HTMLButtonElement | null>(null);
const mode = ref<'login' | 'register'>(
  props.initialMode === 'register' && props.registrationEnabled !== false ? 'register' : 'login',
);
const username = ref('');
const firstname = ref('');
const lastname = ref('');
const email = ref('');
const password = ref('');
const passwordConfirmation = ref('');
const showPassword = ref(false);
const error = ref('');
const submitting = ref(false);
const providers = ref<AuthProviders | null>(null);
const providersUnavailable = ref(false);
// The configured provider supplies the label; SSO methods share the secure backend flow.
const hasSso = computed(() => Boolean(providers.value?.microsoft || providers.value?.google));
const ssoLabel = computed(() =>
  providers.value?.google ? 'Sign in with Google' : 'Sign in with Microsoft',
);

async function loadProviders() {
  // The backend decides which sign-in methods are permitted in this deployment.
  providersUnavailable.value = false;
  try {
    providers.value = await getAuthProviders();
    // An open recovery dialog needs a focus target once its sign-in methods are available.
    if (props.inRecoveryDialog) {
      await nextTick();
      (localUsername.value ?? ssoButton.value)?.focus();
    }
  } catch {
    providersUnavailable.value = true;
  }
}
onMounted(() => {
  const url = new URL(window.location.href);
  if (url.searchParams.has('auth_error')) {
    error.value = 'Single sign-on could not be completed. Please try again or contact IT Support.';
    url.searchParams.delete('auth_error');
    // Removing the provider error leaves the current page and its history position intact.
    window.history.replaceState(window.history.state, '', url);
  }
  void loadProviders();
});

function signInWithSso() {
  // The backend keeps provider tokens private and returns through the existing session check.
  emit('beforeSso');
  submitting.value = true;
  window.location.assign('/api/auth/oidc/login');
}

const isRegister = computed(() => mode.value === 'register');
const showMismatch = computed(
  () =>
    isRegister.value &&
    passwordConfirmation.value !== '' &&
    password.value !== passwordConfirmation.value,
);

function clearPasswords() {
  // Never retain secrets across an interrupted session or an authentication mode change.
  password.value = '';
  passwordConfirmation.value = '';
  showPassword.value = false;
}

watch(
  () => props.interrupted,
  (interrupted) => {
    // The native recovery modal protects the mounted form. Keep only the non-secret fields.
    if (interrupted) clearPasswords();
    else if (providersUnavailable.value) void loadProviders();
  },
);
watch(
  () => props.registrationEnabled === false || props.sessionExpired,
  (loginOnly) => {
    // A deployment may withdraw registration while the visitor is offline.
    if (loginOnly && isRegister.value) {
      mode.value = 'login';
      clearPasswords();
    }
  },
);

function switchMode() {
  if (props.registrationEnabled === false) return;
  mode.value = isRegister.value ? 'login' : 'register';
  error.value = '';
  clearPasswords();
}

async function submit() {
  if (props.interrupted || submitting.value) return;
  error.value = '';
  if (isRegister.value && password.value !== passwordConfirmation.value) {
    error.value = 'Passwords do not match.';
    return;
  }

  submitting.value = true;
  try {
    const user = isRegister.value
      ? await register({
          username: username.value,
          firstname: firstname.value,
          lastname: lastname.value,
          email: email.value,
          password: password.value,
          password_confirmation: passwordConfirmation.value,
        })
      : await login({ username: username.value, password: password.value });
    emit('authenticated', user);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Something went wrong.';
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <main class="login-page" :class="{ 'login-page--expired': sessionExpired }">
    <section class="login-brand-panel" :aria-label="branding.logo_alt">
      <header class="login-brand">
        <img
          class="marketplace-logo"
          :src="assetUrl(branding.logo, 'logo')"
          :alt="branding.logo_alt"
          @error="($event.target as HTMLImageElement).src = fallbackLogo"
        />
        <span class="login-brand__divider" aria-hidden="true"></span>
        <span class="login-brand__name">{{ applicationDisplayName }}</span>
      </header>

      <div class="login-brand-message">
        <h2>{{ branding.headline }}</h2>
        <span class="login-brand-message__accent" aria-hidden="true"></span>
        <p>Data helps us make better decisions today for a brighter tomorrow.</p>
      </div>

      <ul class="login-values" aria-label="Marketplace values">
        <li><MarketplaceIcon name="leaf" /><span>Trusted data</span></li>
        <li><MarketplaceIcon name="users" /><span>Empowered people</span></li>
        <li><MarketplaceIcon name="chart" /><span>Greater impact</span></li>
      </ul>
    </section>

    <section class="login-content" aria-labelledby="auth-title">
      <div v-if="sessionExpired && canClearSession" class="session-reset-action">
        <button
          class="session-reset"
          type="button"
          :disabled="clearingSession"
          :aria-busy="clearingSession"
          :aria-describedby="
            sessionError ? 'expired-session-help expired-session-error' : 'expired-session-help'
          "
          @click="emit('clearSession')"
        >
          <MarketplaceIcon name="trash" />
          {{
            clearingSession
              ? 'Clearing expired session…'
              : sessionError
                ? 'Retry clearing session'
                : 'Clear expired session'
          }}
        </button>
        <p id="expired-session-help">Remove your expired session and start fresh</p>
      </div>
      <section class="login-card">
        <header class="login-intro">
          <h1 id="auth-title">
            <template v-if="sessionExpired">Sign in again</template>
            <template v-else-if="isRegister">Create an account</template>
            <template v-else><span>Welcome to</span> {{ applicationIdentityName }}</template>
          </h1>
          <p class="login-card__description">
            {{
              isRegister
                ? `Create your account to access trusted data across ${branding.organization_short_name}.`
                : `Sign in to find, understand and use trusted data across ${branding.organization_short_name}.`
            }}
          </p>
        </header>

        <div v-if="sessionExpired" class="session-notice" role="alert">
          <span class="session-notice__icon" aria-hidden="true">!</span>
          <div>
            <strong>Your session is no longer valid</strong>
            <p>
              Sign in with the same account to keep your page and unsaved changes, then retry your
              last action.
            </p>
          </div>
        </div>
        <p v-if="sessionError" id="expired-session-error" class="error" role="alert">
          {{ sessionError }}
        </p>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="!providers && !providersUnavailable" role="status">Loading sign-in options…</p>
        <p v-if="providersUnavailable" role="alert">
          Sign-in options are unavailable.
          <button type="button" class="link" @click="loadProviders">Retry</button>
        </p>
        <form v-if="providers?.local" novalidate @submit.prevent="submit">
          <div v-if="isRegister" class="form-field">
            <label for="firstname">First name</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="user" />
              <input
                id="firstname"
                v-model.trim="firstname"
                name="firstname"
                autocomplete="given-name"
                maxlength="255"
                placeholder="Enter your first name"
                required
              />
            </div>
          </div>

          <div v-if="isRegister" class="form-field">
            <label for="lastname">Last name</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="user" />
              <input
                id="lastname"
                v-model.trim="lastname"
                name="lastname"
                autocomplete="family-name"
                maxlength="255"
                placeholder="Enter your last name"
                required
              />
            </div>
          </div>

          <div class="form-field">
            <label for="username">Username</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="user" />
              <input
                id="username"
                ref="localUsername"
                v-model.trim="username"
                name="username"
                type="text"
                autocomplete="username"
                placeholder="Enter your username"
                required
              />
            </div>
          </div>

          <div v-if="isRegister" class="form-field">
            <label for="email">Email</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="document" />
              <input
                id="email"
                v-model.trim="email"
                name="email"
                type="text"
                inputmode="email"
                autocomplete="email"
                placeholder="Enter your email"
              />
            </div>
          </div>

          <div class="form-field">
            <label for="password">Password</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="lock" />
              <input
                id="password"
                v-model="password"
                name="password"
                :type="showPassword ? 'text' : 'password'"
                :autocomplete="isRegister ? 'new-password' : 'current-password'"
                :aria-describedby="isRegister ? 'password-requirements' : undefined"
                placeholder="Enter your password"
                required
              />
              <button
                class="password-toggle"
                type="button"
                :aria-label="showPassword ? 'Hide password' : 'Show password'"
                :aria-pressed="showPassword"
                @click="showPassword = !showPassword"
              >
                <MarketplaceIcon name="eye" />
              </button>
            </div>
            <p v-if="isRegister" id="password-requirements" class="hint password-requirements">
              Use 12 to 128 characters with at least one uppercase letter, one lowercase letter, one
              digit, and one symbol (spaces do not count as symbols).
            </p>
          </div>

          <div v-if="isRegister" class="form-field">
            <label for="password-confirmation">Confirm password</label>
            <div class="input-wrapper">
              <MarketplaceIcon name="lock" />
              <input
                id="password-confirmation"
                v-model="passwordConfirmation"
                name="password-confirmation"
                type="password"
                autocomplete="new-password"
                placeholder="Re-enter your password"
                required
                :aria-invalid="showMismatch"
                aria-describedby="password-match"
              />
            </div>
            <p id="password-match" class="hint" aria-live="polite">
              {{ showMismatch ? 'Passwords do not match.' : '' }}
            </p>
          </div>

          <button
            class="login-submit"
            type="submit"
            :disabled="
              submitting || !username || !password || (isRegister && (!firstname || !lastname))
            "
          >
            {{
              submitting
                ? isRegister
                  ? 'Creating account...'
                  : 'Signing in...'
                : isRegister
                  ? 'Register'
                  : 'Sign in'
            }}
            <MarketplaceIcon v-if="!submitting" name="arrow" />
          </button>
        </form>

        <p v-if="providers?.local && hasSso" class="login-switch login-divider">or</p>
        <button
          v-if="hasSso"
          ref="ssoButton"
          type="button"
          class="login-submit sso-login"
          :disabled="submitting"
          @click="signInWithSso"
        >
          <img
            v-if="providers?.microsoft && !providers.google"
            class="sso-logo"
            :src="microsoftLogo"
            alt=""
            aria-hidden="true"
          />
          {{ submitting ? 'Redirecting…' : ssoLabel }}
        </button>

        <p
          v-if="providers?.local && !sessionExpired && registrationEnabled !== false"
          class="login-switch"
        >
          {{ isRegister ? 'Already have an account?' : 'No account yet?' }}
          <button type="button" class="link" @click="switchMode">
            {{ isRegister ? 'Log in' : 'Register' }}
          </button>
        </p>
      </section>
    </section>
  </main>
</template>

<style scoped>
.login-submit.sso-login {
  border: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}

.login-submit.sso-login:hover:not(:disabled) {
  background: var(--bg-subtle);
}

.session-notice {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-warning-bg);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  line-height: calc(var(--space-5) - var(--space-1));
}

.session-notice strong {
  display: block;
  margin-bottom: var(--space-1);
}

.session-notice__icon {
  display: grid;
  width: var(--space-6);
  height: var(--space-6);
  flex: 0 0 var(--space-6);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--brand-motif-dark);
  color: var(--neutral-000);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}

.session-reset-action {
  display: grid;
  justify-self: end;
  gap: var(--space-2);
  text-align: center;
}

.session-reset-action p {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.session-reset {
  display: inline-flex;
  min-height: var(--form-select-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-5);
  border: var(--border-width) solid color-mix(in srgb, var(--status-danger) 30%, var(--bg-surface));
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--status-danger-bg) 15%, var(--bg-surface));
  color: var(--status-danger);
  font-size: var(--font-size-small);
}

.session-reset:hover:not(:disabled) {
  background: var(--status-danger-bg);
}

.session-reset:active:not(:disabled) {
  border-color: var(--status-danger);
}

.session-reset:disabled {
  color: var(--fg-muted);
}

.session-reset :deep(.icon) {
  width: var(--space-5);
  height: var(--space-5);
}

.sso-logo {
  width: var(--space-5);
  height: var(--space-5);
}

.login-page.login-page--expired {
  grid-template-columns: minmax(0, 48%) minmax(0, 1fr);
}

.login-page--expired .login-brand-panel {
  padding: var(--space-5) var(--space-8) var(--space-6);
}

.login-page--expired .login-brand-message h2 {
  color: var(--action-bg);
  font-size: clamp(var(--font-size-hero), 3.8vw, calc(var(--font-size-hero) + var(--space-2)));
}

.login-page--expired .login-brand-message {
  padding-block: var(--space-5) var(--space-9);
}

.login-page--expired .login-brand-message__accent {
  width: calc(var(--space-10) + var(--space-3));
  margin-block: var(--space-4);
}

.login-page--expired .login-brand-message p {
  max-width: 22rem;
}

.login-page--expired .login-values li {
  font-size: var(--font-size-small);
  font-weight: normal;
}

.login-page--expired .login-values li + li {
  padding-inline-start: var(--space-3);
  border-inline-start: var(--border-width) solid
    color-mix(in srgb, var(--neutral-000) 40%, transparent);
}

.login-page--expired .login-content {
  grid-template-columns: minmax(0, 32.5rem);
  grid-template-rows: none;
  grid-auto-rows: max-content;
  align-content: center;
  justify-content: center;
  gap: var(--space-6);
  padding: var(--space-4) var(--space-7) var(--space-6);
}

.login-page--expired .login-content::before {
  display: none;
}

.login-page--expired .login-card {
  width: 100%;
  padding-top: var(--space-6);
  box-shadow: var(--shadow-xs);
}

.login-page--expired .login-card__description {
  margin-bottom: var(--space-5);
}

.login-page--expired .form-field {
  gap: var(--space-1);
}

.login-page--expired .input-wrapper {
  min-height: var(--space-8);
}

.login-page--expired .input-wrapper input {
  min-height: var(--space-8);
}

.login-page--expired .login-submit {
  min-height: calc(var(--space-8) + var(--border-width) * 2);
}

.login-page--expired .login-submit:active:not(:disabled, .sso-login) {
  background: var(--action-bg-active);
}

.login-page--expired .login-divider {
  gap: var(--space-4);
  margin-top: var(--space-4);
}

.login-page--expired .login-divider::before,
.login-page--expired .login-divider::after {
  height: var(--border-width);
  flex: 1;
  background: var(--border-subtle);
  content: '';
}
.login-page {
  display: grid;
  width: 100%;
  min-height: 100vh;
  grid-template-columns: minmax(0, 46%) minmax(0, 1fr);
  padding: 0;
  place-items: stretch;
  background: var(--bg-canvas);
}

.login-brand-panel {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 100vh;
  flex-direction: column;
  overflow: hidden;
  padding: var(--space-8) var(--space-9);
  background-color: var(--hero-surface);
  background-image:
    linear-gradient(
      180deg,
      rgba(255, 255, 255, 0.7) 0%,
      rgba(255, 255, 255, 0.27) 52%,
      rgba(16, 24, 32, 0.3) 100%
    ),
    url('../../assets/branding/heroes/sign-in-blue.webp');
  background-position: center;
  background-repeat: no-repeat;
  background-size: cover;
}

.login-brand {
  display: flex;
  align-items: center;
  gap: var(--space-4);
}

.login-brand__divider {
  width: 1px;
  height: 32px;
  background: var(--border-default);
}

.login-brand__name {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}

.login-brand-message {
  width: min(100%, 30rem);
  margin-block: auto;
  padding-block: var(--space-8);
}

.login-brand-message h2 {
  color: var(--link-hover);
  font-size: var(--font-size-hero);
  font-weight: 700;
  line-height: 1.15;
}

/* The brand image stays light at the top in dark mode, so the intro text must be dark to remain readable. */
:root[data-theme='dark'] .login-brand__name,
:root[data-theme='dark'] .login-brand-message h2,
:root[data-theme='dark'] .login-brand-message p {
  color: var(--neutral-dark-950);
}

.login-brand-message__accent {
  display: block;
  width: 76px;
  height: 5px;
  margin-block: var(--space-5);
  border-radius: var(--radius-pill);
  background: var(--brand-motif);
}

.login-brand-message p {
  max-width: 26rem;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.55;
}

.login-values {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3) var(--space-2);
  padding: 0;
  margin: 0;
  color: var(--neutral-000);
  list-style: none;
  text-shadow: 0 1px 3px rgba(16, 24, 32, 0.42);
}

.login-values li {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-control);
  font-weight: 600;
  white-space: nowrap;
}

.login-values :deep(.icon) {
  width: 22px;
  height: 22px;
}

.login-content {
  position: relative;
  isolation: isolate;
  display: grid;
  min-width: 0;
  min-height: 100vh;
  grid-template-rows: 1fr auto;
  justify-items: center;
  padding: var(--space-9) var(--space-7) var(--space-4);
  background: var(--bg-canvas);
}

.login-content::before {
  position: absolute;
  z-index: -1;
  top: 0;
  right: 0;
  width: min(72%, 38rem);
  height: 22rem;
  background: radial-gradient(ellipse at 85% 15%, var(--bg-subtle), transparent 72%);
  content: '';
  pointer-events: none;
}

.login-card {
  align-self: center;
  width: min(100%, 510px);
  padding: var(--space-7);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.login-intro h1 {
  color: var(--fg-primary);
  font-size: var(--font-size-page-heading);
  font-weight: 700;
  line-height: 1.16;
}

.login-intro h1 span {
  display: block;
}

.login-card__description {
  margin-block: var(--space-3) var(--space-6);
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: 1.5;
}

.form-field {
  display: grid;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
}

.form-field label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}

.input-wrapper {
  display: flex;
  min-width: 0;
  min-height: 52px;
  align-items: center;
  gap: var(--space-3);
  padding-inline: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  transition:
    border-color var(--motion),
    box-shadow var(--motion);
}

.input-wrapper:focus-within {
  border-color: var(--link-color);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.input-wrapper > :deep(.icon) {
  width: 20px;
  height: 20px;
}

.input-wrapper input {
  width: 100%;
  min-width: 0;
  min-height: 50px;
  padding: var(--space-3) 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-body);
}

.input-wrapper input::placeholder {
  color: var(--fg-muted);
  opacity: 1;
}

.password-toggle {
  display: inline-grid;
  width: 40px;
  height: 40px;
  flex: 0 0 40px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
}

.password-toggle:hover {
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.password-toggle :deep(.icon) {
  width: 20px;
  height: 20px;
}

.hint,
.error {
  min-height: 1.25rem;
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-small);
}

.password-requirements {
  color: var(--fg-secondary);
}

.login-submit {
  display: inline-flex;
  width: 100%;
  min-height: 54px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border: 0;
  border-radius: var(--radius-md);
  background: var(--action-bg);
  color: var(--action-text);
  font-size: var(--font-size-control);
  font-weight: 600;
  transition: background-color var(--motion);
}

.login-submit:hover:not(:disabled) {
  background: var(--action-bg-hover);
}

.login-submit:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}

.login-submit :deep(.icon) {
  width: 18px;
  height: 18px;
}

.login-switch {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: var(--space-1);
  margin-top: var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

.login-switch .link {
  min-height: 40px;
  padding: 0 var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font-size: inherit;
  font-weight: 600;
}

.login-switch .link:hover {
  color: var(--link-hover);
  text-decoration: underline;
}

@media (max-width: 1100px) {
  .login-page {
    grid-template-columns: minmax(380px, 40%) minmax(0, 1fr);
  }

  .login-brand-panel {
    padding-inline: var(--space-5);
  }

  .login-content {
    padding-inline: var(--space-5);
  }

  .login-page--expired .login-brand-panel,
  .login-page--expired .login-content {
    padding-inline: var(--space-5);
  }

  .login-page--expired .login-card {
    padding: var(--space-6) var(--space-5);
  }

  .login-values {
    gap: var(--space-3);
  }

  .login-values li {
    font-size: var(--font-size-caption);
  }
}

@media (max-width: 760px) {
  .login-page {
    display: block;
  }

  .login-brand-panel {
    min-height: 0;
    height: 120px;
    padding: 0 var(--space-5);
    background-position: center 45%;
  }

  .login-brand-message,
  .login-values {
    display: none;
  }

  .login-brand {
    height: 100%;
  }

  .login-content {
    min-height: calc(100vh - 120px);
    grid-template-rows: 1fr auto;
    padding: var(--space-6) var(--space-4) var(--space-4);
  }

  .login-page--expired .login-brand-panel {
    padding: 0 var(--space-5);
  }

  .login-page--expired .login-content {
    align-content: start;
    gap: var(--space-5);
    padding: var(--space-5) var(--space-4);
  }

  .login-card {
    align-self: start;
    padding: var(--space-6) var(--space-5);
  }

  .login-intro h1 {
    font-size: var(--font-size-brand);
  }
}

@media (max-width: 380px) {
  .login-brand__name {
    font-size: var(--font-size-body);
  }

  .login-card {
    padding-inline: var(--space-4);
  }
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
  }
}
</style>
