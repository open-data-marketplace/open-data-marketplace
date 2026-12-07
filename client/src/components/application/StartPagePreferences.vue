<script setup lang="ts">
import { computed, ref } from 'vue';
import { saveStartPage, type User } from '../../services/auth';

const props = defineProps<{ user: User }>();
const emit = defineEmits<{ saved: [user: User] }>();
const dialog = ref<HTMLDialogElement | null>(null);
const choice = ref<'home' | 'domain'>('home');
const domainId = ref<number | null>(null);
const saving = ref(false);
const error = ref('');

// A Data Domain appears once even when the user has several responsibilities in it.
const domains = computed(() => {
  const options = new Map<number, { id: number; name: string; roles: string[] }>();
  for (const { domain, role_label } of props.user.roles_and_responsibilities) {
    const option = options.get(domain.id) ?? { ...domain, roles: [] };
    option.roles.push(role_label);
    options.set(domain.id, option);
  }
  return [...options.values()].sort((first, second) => first.name.localeCompare(second.name));
});
const validDomain = computed(() => domains.value.some(({ id }) => id === domainId.value));

function open() {
  // Opening the dialog restores the saved selection and discards any cancelled draft.
  domainId.value = props.user.start_domain_id ?? null;
  choice.value = validDomain.value ? 'domain' : 'home';
  error.value = '';
  dialog.value?.showModal();
}
defineExpose({ open });

async function save() {
  // Apply the new start page on a future visit and keep the current page open.
  if (saving.value || (choice.value === 'domain' && !validDomain.value)) return;
  saving.value = true;
  error.value = '';
  try {
    const updatedUser = await saveStartPage({
      start_domain_id: choice.value === 'domain' ? domainId.value : null,
    });
    emit('saved', updatedUser);
    dialog.value?.close();
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : 'Could not save your preferences.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="start-page-dialog"
    aria-labelledby="start-page-title"
    @cancel="saving && $event.preventDefault()"
  >
    <button
      class="icon-button dialog-close"
      type="button"
      aria-label="Close preferences"
      :disabled="saving"
      @click="dialog?.close()"
    >
      &times;
    </button>
    <h2 id="start-page-title">User preferences</h2>
    <form @submit.prevent="save">
      <fieldset class="start-page-options" :disabled="saving" aria-describedby="start-page-help">
        <legend>Start page</legend>
        <p id="start-page-help">
          Choose where Marketplace opens when you visit without a direct link.
        </p>
        <label class="start-page-option">
          <input v-model="choice" type="radio" name="start-page" value="home" />
          Marketplace Home
        </label>
        <label class="start-page-option">
          <input
            v-model="choice"
            type="radio"
            name="start-page"
            value="domain"
            :disabled="domains.length === 0"
          />
          Data Domain overview
        </label>
        <p v-if="domains.length === 0">You have no Data Domain assignments.</p>
        <fieldset v-else-if="choice === 'domain'" class="start-page-domains">
          <legend>Data Domain</legend>
          <label v-for="domain in domains" :key="domain.id" class="start-page-option">
            <span>
              {{ domain.name }}
              <small>{{ domain.roles.join(', ') }}</small>
            </span>
            <input v-model="domainId" type="radio" name="start-domain" :value="domain.id" />
          </label>
        </fieldset>
      </fieldset>
      <p v-if="error" class="start-page-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button
          class="button button-secondary"
          type="button"
          :disabled="saving"
          @click="dialog?.close()"
        >
          Cancel
        </button>
        <button
          class="button"
          type="submit"
          :disabled="saving || (choice === 'domain' && !validDomain)"
        >
          {{ saving ? 'Saving…' : 'Save preferences' }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
/* Keep the dialog readable on narrow screens and long assignment lists. */
.start-page-dialog {
  max-width: 35rem;
  max-height: calc(100dvh - var(--space-6));
}

fieldset {
  min-inline-size: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

legend {
  font-weight: var(--font-weight-semibold);
}

.start-page-options > p {
  margin-block: var(--space-2);
}

.start-page-option {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding-block: var(--space-2);
  font-weight: var(--font-weight-semibold);
}

.start-page-option input {
  flex: none;
  accent-color: var(--action-bg);
}

/* Show responsibilities beneath each name within the single-choice domain list. */
.start-page-domains {
  margin-inline-start: var(--space-4);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}

.start-page-domains .start-page-option {
  justify-content: space-between;
}

.start-page-domains .start-page-option + .start-page-option {
  border-top: 1px solid var(--border-default);
}

.start-page-option small {
  display: block;
  color: var(--fg-secondary);
  font-weight: normal;
}

.start-page-error {
  margin-top: var(--space-3);
  color: var(--status-danger);
}

.dialog-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
}
</style>
