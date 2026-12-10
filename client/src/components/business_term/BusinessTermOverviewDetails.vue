<script setup lang="ts">
import type { BusinessTerm } from '../../services/businessTerms';
import type { BusinessTermOverview } from '../../services/generated/business_term_overview';
import UserLink from '../shared/UserLink.vue';

defineProps<{ term: BusinessTerm; overview: BusinessTermOverview }>();
</script>

<template>
  <section class="business-term-overview-details" aria-labelledby="business-term-details-title">
    <h2 id="business-term-details-title">Details</h2>
    <div class="business-term-overview-details__columns">
      <dl>
        <div>
          <!-- Business Terms identify their owning container as a Glossary. -->
          <dt>Glossary</dt>
          <dd>
            <a :href="`#glossary/${overview.collection.id}`">{{ overview.collection.name }}</a>
          </dd>
        </div>
        <div>
          <dt>Data domain</dt>
          <dd>
            <a :href="`#domains/${overview.data_domain.id}`">{{ overview.data_domain.name }}</a>
          </dd>
        </div>
        <div>
          <dt>Business owner</dt>
          <dd>
            <UserLink
              :user-id="overview.owner.id"
              :display-name="overview.owner.display_name"
              show-avatar
            />
          </dd>
        </div>
      </dl>
      <dl>
        <div>
          <dt>Type</dt>
          <dd>Business term</dd>
        </div>
        <div>
          <dt>Parent term</dt>
          <dd>
            <a v-if="term.parent" :href="`#business-terms/${term.parent.id}`">{{
              term.parent.name
            }}</a
            ><span v-else>None</span>
          </dd>
        </div>
        <div>
          <dt>Related terms</dt>
          <dd>
            <ul v-if="overview.related_terms.length">
              <li v-for="related in overview.related_terms" :key="related.id">
                <a :href="`#business-terms/${related.id}`">{{ related.name }}</a>
              </li>
            </ul>
            <span v-else>No published related terms.</span>
            <a
              v-if="overview.related_term_count > overview.related_terms.length"
              :href="`#business-terms/${term.id}/relationships`"
              >View all ({{ overview.related_term_count }})</a
            >
          </dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<style scoped>
/* The parent overview owns the card surface while Details keeps its own accessible heading. */
.business-term-overview-details h2 {
  margin: 0 0 var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.business-term-overview-details__columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
}
.business-term-overview-details dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-content: start;
  gap: var(--space-2);
  margin: 0;
}
.business-term-overview-details dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.65fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.business-term-overview-details dt,
.business-term-overview-details dd {
  margin: 0;
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.business-term-overview-details dt {
  color: var(--fg-muted);
  font-weight: normal;
}
.business-term-overview-details ul {
  padding: 0;
  margin: 0;
  list-style: none;
}
.business-term-overview-details li + li {
  margin-top: var(--space-1);
}
.business-term-overview-details a {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.business-term-overview-details a:hover {
  text-decoration: underline;
}
.business-term-overview-details dl:last-child a {
  color: var(--status-success);
}
@media (max-width: 700px) {
  .business-term-overview-details__columns {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
