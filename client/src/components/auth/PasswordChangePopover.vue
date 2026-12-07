<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue';
import { CheckCircle2, Eye, EyeOff, Info, LockKeyhole, X } from '@lucide/vue';
import { ApiError, updateUser, type User } from '../../services/auth';

const props = defineProps<{ user: User; anchorName: string }>();
const emit = defineEmits<{ updated: [user: User] }>();
const id = useId();
const panel = ref<HTMLElement | null>(null);
const currentInput = ref<HTMLInputElement | null>(null);
const confirmationInput = ref<HTMLInputElement | null>(null);
const errorMessage = ref<HTMLElement | null>(null);
const visible = ref(false);
const saving = ref(false);
const succeeded = ref(false);
const currentPassword = ref('');
const password = ref('');
const confirmation = ref('');
const showCurrent = ref(false);
const showNew = ref(false);
const showConfirmation = ref(false);
const error = ref('');
const errorField = ref<'current' | 'confirmation' | null>(null);
const position = ref<Record<string, string>>({});
const nativePopover = typeof HTMLElement.prototype.showPopover === 'function';
const passwordsMatch = computed(
  () => confirmation.value !== '' && confirmation.value === password.value,
);
let anchor: HTMLElement | null = null;
let mounted = true;

function clearCredentials() {
  // Password drafts belong only to this attempt and never survive closing or reopening the popup.
  currentPassword.value = '';
  password.value = '';
  confirmation.value = '';
  showCurrent.value = false;
  showNew.value = false;
  showConfirmation.value = false;
  error.value = '';
  errorField.value = null;
}

function positionPanel() {
  // Keep the popup below the account control in browsers without CSS anchors and above mobile keyboards.
  if (!anchor || !panel.value || !visible.value) return;
  const bounds = anchor.getBoundingClientRect();
  const styles = getComputedStyle(panel.value);
  const gap = parseFloat(styles.getPropertyValue('--space-2')) || 0;
  const gutter = parseFloat(styles.getPropertyValue('--space-4')) || 0;
  const viewport = window.visualViewport;
  const headerHeight = parseFloat(styles.getPropertyValue('--app-header-height')) || 0;
  const top = Math.max(gutter, headerHeight + gap, bounds.bottom + gap);
  const maximumRight = window.innerWidth - panel.value.getBoundingClientRect().width - gutter;
  const right = Math.max(gutter, Math.min(window.innerWidth - bounds.right, maximumRight));
  position.value = {
    '--password-top': `${top}px`,
    '--password-right': `${right}px`,
    '--password-arrow-right': `${Math.max(gutter, window.innerWidth - right - (bounds.left + bounds.width / 2) - gutter / 2)}px`,
    '--password-max-height': `${Math.max(0, (viewport?.height ?? window.innerHeight) + (viewport?.offsetTop ?? 0) - top - gutter)}px`,
  };
}

async function open(source: HTMLElement) {
  // A persistent navbar anchor remains available after its account dropdown has closed.
  if (saving.value) return;
  anchor = source;
  clearCredentials();
  succeeded.value = false;
  visible.value = true;
  await nextTick();
  if (!mounted || !visible.value) return;
  panel.value?.showPopover?.();
  positionPanel();
  await nextTick();
  // A previous narrow-screen attempt may have scrolled to its footer; reopen at the current password.
  const body = panel.value?.querySelector<HTMLElement>('.password-change__body');
  if (body) body.scrollTop = 0;
  currentInput.value?.focus({ preventScroll: true });
}

function close(restoreFocus = false) {
  // Explicit dismissal restores the account trigger; outside clicks keep their chosen focus target.
  if (nativePopover && panel.value?.matches(':popover-open')) panel.value.hidePopover();
  visible.value = false;
  clearCredentials();
  if (restoreFocus) anchor?.focus({ preventScroll: true });
}

function beforeToggle(event: Event) {
  // Native light-dismiss and Escape must discard secret drafts just like the Cancel action.
  if ('newState' in event && event.newState === 'closed') {
    visible.value = false;
    clearCredentials();
  }
}

function dismissOutside(event: PointerEvent) {
  // The manual fallback mirrors native light-dismiss without adding a modal backdrop.
  if (nativePopover || !visible.value || !(event.target instanceof Node)) return;
  if (!panel.value?.contains(event.target)) close();
}

function escape(event: KeyboardEvent) {
  // This is a non-modal dialog: Escape closes it, while Tab can continue into the page.
  if (event.key !== 'Escape' || !visible.value || event.defaultPrevented) return;
  event.preventDefault();
  close(true);
}

function clearError() {
  // Editing clears stale feedback; errors are announced only after a submission attempt.
  error.value = '';
  errorField.value = null;
}

async function submit() {
  // The API verifies the caller's current password and applies the shared local password policy.
  if (saving.value) return;
  clearError();
  if (password.value !== confirmation.value) {
    error.value = 'New password and confirmation must match exactly.';
    errorField.value = 'confirmation';
    confirmationInput.value?.focus();
    return;
  }
  saving.value = true;
  try {
    const updated = await updateUser(props.user.id, {
      username: props.user.username,
      email: props.user.email,
      current_password: currentPassword.value,
      password: password.value,
    });
    if (!mounted) return;
    clearCredentials();
    succeeded.value = true;
    emit('updated', updated);
    await nextTick();
    panel.value?.querySelector<HTMLButtonElement>('[data-password-done]')?.focus();
  } catch (caught) {
    if (!mounted || !visible.value) return;
    error.value =
      caught instanceof Error
        ? caught.message
        : 'Your password could not be updated. Please try again.';
    errorField.value = caught instanceof ApiError && caught.status === 403 ? 'current' : null;
    // Re-enable rejected inputs before returning keyboard focus to the field that needs correction.
    saving.value = false;
    await nextTick();
    (errorField.value === 'current' ? currentInput.value : errorMessage.value)?.focus();
  } finally {
    if (mounted) saving.value = false;
  }
}

onMounted(() => {
  // Resize and scroll keep fallback positioning aligned without installing overlay dependencies.
  document.addEventListener('pointerdown', dismissOutside);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', positionPanel);
  window.addEventListener('scroll', positionPanel, true);
  window.visualViewport?.addEventListener('resize', positionPanel);
  window.visualViewport?.addEventListener('scroll', positionPanel);
});
onBeforeUnmount(() => {
  // A response for a departed account cannot update the next signed-in person's session UI.
  mounted = false;
  clearCredentials();
  document.removeEventListener('pointerdown', dismissOutside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', positionPanel);
  window.removeEventListener('scroll', positionPanel, true);
  window.visualViewport?.removeEventListener('resize', positionPanel);
  window.visualViewport?.removeEventListener('scroll', positionPanel);
});
defineExpose({ open, close });
</script>

<template>
  <section
    :id="`${id}-password-popover`"
    ref="panel"
    class="password-change"
    :class="{ 'password-change--fallback': !nativePopover }"
    :style="{ '--password-anchor': anchorName, ...position }"
    :popover="nativePopover ? 'auto' : undefined"
    :hidden="!visible"
    role="dialog"
    aria-modal="false"
    :aria-labelledby="`${id}-password-title`"
    @beforetoggle="beforeToggle"
  >
    <div class="password-change__body">
      <header class="password-change__header">
        <div>
          <p class="password-change__identity">{{ user.username }}</p>
          <h2 :id="`${id}-password-title`">Change password</h2>
        </div>
        <button
          class="password-change__icon-button"
          type="button"
          aria-label="Close password change"
          :disabled="saving"
          @click="close(true)"
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <template v-if="succeeded">
        <p class="password-change__success" role="status">
          <CheckCircle2 aria-hidden="true" />Your password has been updated.
        </p>
        <p class="password-change__description">
          Other sessions have been signed out. You can continue using this session.
        </p>
        <footer class="password-change__footer">
          <button
            data-password-done
            class="button button-primary"
            type="button"
            @click="close(true)"
          >
            Done
          </button>
        </footer>
      </template>
      <form v-else :aria-busy="saving" @submit.prevent="submit">
        <p class="password-change__description">
          Confirm your current password to choose a new one.
        </p>
        <input type="hidden" name="username" autocomplete="username" :value="user.username" />
        <div class="password-change__field">
          <label :for="`${id}-current`">Current password</label>
          <div class="password-change__input">
            <LockKeyhole aria-hidden="true" />
            <input
              :id="`${id}-current`"
              ref="currentInput"
              v-model="currentPassword"
              name="current_password"
              :type="showCurrent ? 'text' : 'password'"
              autocomplete="current-password"
              required
              :disabled="saving"
              :aria-invalid="errorField === 'current' ? true : undefined"
              :aria-describedby="errorField === 'current' ? `${id}-error` : undefined"
              @input="clearError"
            />
            <button
              type="button"
              class="password-change__icon-button"
              :aria-label="showCurrent ? 'Hide current password' : 'Show current password'"
              :aria-pressed="showCurrent"
              :disabled="saving"
              @click="showCurrent = !showCurrent"
            >
              <component :is="showCurrent ? EyeOff : Eye" aria-hidden="true" />
            </button>
          </div>
        </div>
        <div class="password-change__field">
          <label :for="`${id}-new`">New password</label>
          <div class="password-change__input">
            <LockKeyhole aria-hidden="true" />
            <input
              :id="`${id}-new`"
              v-model="password"
              name="password"
              :type="showNew ? 'text' : 'password'"
              autocomplete="new-password"
              minlength="12"
              maxlength="128"
              required
              :disabled="saving"
              :aria-describedby="`${id}-requirements`"
              @input="clearError"
            />
            <button
              type="button"
              class="password-change__icon-button"
              :aria-label="showNew ? 'Hide new password' : 'Show new password'"
              :aria-pressed="showNew"
              :disabled="saving"
              @click="showNew = !showNew"
            >
              <component :is="showNew ? EyeOff : Eye" aria-hidden="true" />
            </button>
          </div>
          <p :id="`${id}-requirements`" class="password-change__help">
            12–128 characters with uppercase, lowercase, a number and a symbol.
          </p>
        </div>
        <div class="password-change__field">
          <label :for="`${id}-confirmation`">Confirm new password</label>
          <div class="password-change__input">
            <LockKeyhole aria-hidden="true" />
            <input
              :id="`${id}-confirmation`"
              ref="confirmationInput"
              v-model="confirmation"
              name="password_confirmation"
              :type="showConfirmation ? 'text' : 'password'"
              autocomplete="new-password"
              required
              :disabled="saving"
              :aria-invalid="errorField === 'confirmation' ? true : undefined"
              :aria-describedby="errorField === 'confirmation' ? `${id}-error` : undefined"
              @input="clearError"
            />
            <button
              type="button"
              class="password-change__icon-button"
              :aria-label="
                showConfirmation ? 'Hide password confirmation' : 'Show password confirmation'
              "
              :aria-pressed="showConfirmation"
              :disabled="saving"
              @click="showConfirmation = !showConfirmation"
            >
              <component :is="showConfirmation ? EyeOff : Eye" aria-hidden="true" />
            </button>
          </div>
          <p v-if="passwordsMatch" class="password-change__match">
            <CheckCircle2 aria-hidden="true" />Passwords match.
          </p>
        </div>
        <p
          v-if="error"
          :id="`${id}-error`"
          ref="errorMessage"
          class="password-change__error"
          role="alert"
          tabindex="-1"
        >
          {{ error }}
        </p>
        <p class="password-change__notice">
          <Info aria-hidden="true" />Other sessions will be signed out.
        </p>
        <footer class="password-change__footer">
          <button
            class="button button-secondary"
            type="button"
            :disabled="saving"
            @click="close(true)"
          >
            Cancel
          </button>
          <button class="button button-primary" type="submit" :disabled="saving">
            {{ saving ? 'Updating password…' : 'Update password' }}
          </button>
        </footer>
      </form>
    </div>
  </section>
</template>

<style scoped>
/* A native non-modal popover stays attached to the account control without dimming the page. */
.password-change {
  position: fixed;
  inset: auto;
  top: var(--password-top, calc(var(--app-header-height) + var(--space-2)));
  right: var(--password-right, var(--space-4));
  box-sizing: border-box;
  width: min(
    calc(var(--navigation-panel-width) + var(--space-6)),
    calc(100vw - 2 * var(--space-4))
  );
  margin: 0;
  overflow: visible;
  padding: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--navigation-panel-shadow);
  text-align: start;
}
.password-change::before {
  content: '';
  position: absolute;
  top: calc(-1 * var(--space-2));
  right: var(--password-arrow-right, var(--space-5));
  width: var(--space-4);
  height: var(--space-4);
  transform: rotate(45deg);
  border-top: var(--border-width) solid var(--border-default);
  border-left: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
}
.password-change__body {
  box-sizing: border-box;
  max-height: var(--password-max-height, calc(100dvh - var(--app-header-height) - var(--space-5)));
  overflow: auto;
  padding: var(--space-5);
}
.password-change[hidden] {
  display: none;
}
.password-change--fallback {
  z-index: var(--breadcrumb-menu-layer);
}
@supports (top: anchor(bottom)) {
  .password-change {
    position-anchor: var(--password-anchor);
    top: max(
      calc(var(--app-header-height) + var(--space-2)),
      calc(anchor(bottom) + var(--space-2))
    );
    right: clamp(
      var(--space-4),
      anchor(right),
      max(
        var(--space-4),
        calc(100vw - var(--navigation-panel-width) - var(--space-6) - var(--space-4))
      )
    );
  }
}
.password-change__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}
.password-change__identity {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.password-change h2 {
  margin: 0;
  font-size: var(--font-size-section-heading);
  line-height: 1.3;
}
.password-change__description {
  margin: var(--space-3) 0 var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.password-change__field {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-4);
}
.password-change label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.password-change__input {
  display: flex;
  align-items: center;
  min-height: var(--form-control-height);
  gap: var(--space-2);
  padding-inline: var(--space-3) var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.password-change__input:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.password-change__input:has([aria-invalid='true']) {
  border-color: var(--status-danger);
}
.password-change input:not([type='hidden']) {
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
}
.password-change__icon-button {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  min-width: var(--space-7);
  min-height: var(--space-7);
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
}
.password-change__icon-button:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--fg-primary);
}
.password-change__icon-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.password-change :disabled {
  opacity: var(--disabled-opacity);
  cursor: wait;
}
.password-change svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  flex: 0 0 auto;
}
.password-change__help {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}
.password-change__match,
.password-change__notice,
.password-change__success {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.password-change__match,
.password-change__success {
  color: var(--status-success);
}
.password-change__notice {
  margin-block: var(--space-5);
  color: var(--fg-secondary);
}
.password-change__success {
  margin-top: var(--space-5);
}
.password-change__error {
  color: var(--status-danger);
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.password-change__footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
</style>
