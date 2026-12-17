<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { getMcpReference } from '../../services/externalAgents';
import type { McpReference } from '../../services/generated/mcp_reference';
import type { McpToolReference } from '../../services/generated/mcp_tool_reference';

const props = defineProps<{ toolName?: string }>();
const emit = defineEmits<{ select: [name: string] }>();
const document = ref<McpReference | null>(null);
const loading = ref(true);
const error = ref('');
const query = ref('');
const independentOnly = ref(false);
const heading = ref<HTMLElement | null>(null);
const toolHeading = ref<HTMLElement | null>(null);
const copied = ref(false);
const copyError = ref('');
let active = true;
defineExpose({ focusHeading: () => heading.value?.focus() });
onMounted(load);
onBeforeUnmount(() => {
  active = false;
});
async function load() {
  // Read schemas and reviewed access facts from the same registered surface the MCP server advertises.
  loading.value = true;
  error.value = '';
  try {
    const result = await getMcpReference();
    if (active) document.value = result;
  } catch {
    if (active)
      error.value =
        'MCP reference could not be loaded. Retry to read the current registered contract.';
  } finally {
    if (active) loading.value = false;
  }
}
const tools = computed(() =>
  (document.value?.tools ?? []).filter(
    (tool) =>
      (!independentOnly.value || tool.supported_callers.includes('external_agent')) &&
      `${tool.name} ${tool.description}`.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
);
const selected = computed(
  () =>
    tools.value.find((tool) => tool.name === props.toolName) ??
    tools.value.find((tool) => tool.name === 'data_product_search') ??
    tools.value[0],
);
watch(
  () => selected.value?.name,
  () => {
    // Filtering can replace the selected tool even without a navigation click.
    copied.value = false;
    copyError.value = '';
  },
);
const responseExamples = computed(() => {
  // Only present examples published by the server's output schema.
  const examples = selected.value?.output_schema?.examples;
  return Array.isArray(examples) ? examples.map((value) => JSON.stringify(value, null, 2)) : [];
});
const connectionExample = `import asyncio
import os
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

async def main():
    transport = StreamableHttpTransport(
        os.environ["MCP_URL"],
        headers={"Authorization": f"Bearer {os.environ['AGENT_TOKEN']}"},
    )
    async with Client(transport) as client:
        tools = await client.list_tools()
        if any(tool.name == "data_product_search" for tool in tools):
            result = await client.call_tool_mcp(
                "data_product_search", {"input": {"query": "Finance", "limit": 10}}
            )
            print(result.content if result.is_error else result.structured_content)

asyncio.run(main())`;
const workflowStarts = [
  {
    tool: 'data_product_search',
    label: 'Find Data Products',
    next: 'Use a returned Product ID with data_product_get.',
  },
  {
    tool: 'business_term_get_workspace',
    label: 'Edit a Business Term',
    next: 'Pass the current row version to business_term_update. Review the saved draft before publishing.',
  },
  {
    tool: 'data_issue_report',
    label: 'Report an Issue',
    next: 'Keep the request key and use the returned Issue ID to retrieve its current version.',
  },
  {
    tool: 'data_asset_update_lineage',
    label: 'Record Asset lineage',
    next: 'Resolve both endpoints, then save the directed edge and retain its receipt.',
  },
  {
    tool: 'data_quality_create_check',
    label: 'Register a Data Quality Check',
    next: 'Pass the returned check ID to data_quality_get_check_history using its separate grant.',
  },
];
const workflows = computed(() =>
  workflowStarts.filter(({ tool }) => document.value?.tools.some((entry) => entry.name === tool)),
);
function selectTool(name: string) {
  // Keep the selected tool addressable through the portal route.
  emit('select', name);
}
function openWorkflow(name: string) {
  // A workflow link selects the registered tool and moves keyboard focus to its documentation.
  query.value = '';
  selectTool(name);
  void nextTick(() => toolHeading.value?.focus());
}
function record(value: unknown): value is Record<string, unknown> {
  // JSON Schema has open vocabulary; narrow objects before traversing registered fields.
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function example(
  schema: Record<string, unknown>,
  root: Record<string, unknown>,
  depth = 0,
): unknown {
  // Illustrative required fields come from the schema; recursive definitions remain bounded.
  if (depth > 4) return 'REPLACE_WITH_VALUE';
  if (typeof schema.$ref === 'string') {
    const definitions = root.$defs;
    const target = record(definitions)
      ? definitions[schema.$ref.split('/').slice(-1)[0] ?? '']
      : undefined;
    return record(target) ? example(target, root, depth + 1) : 'REPLACE_WITH_VALUE';
  }
  if ('const' in schema) return schema.const;
  // Contract examples can express constraints across fields, such as two distinct lineage endpoints.
  if (Array.isArray(schema.examples) && schema.examples.length) return schema.examples[0];
  if ('default' in schema && schema.default !== null) return schema.default;
  if (Array.isArray(schema.enum)) return schema.enum[0];
  if (Array.isArray(schema.anyOf)) {
    const variant = schema.anyOf.find((value) => record(value) && value.type !== 'null');
    if (record(variant)) return example(variant, root, depth + 1);
  }
  if (schema.type === 'object' || record(schema.properties)) {
    const properties = record(schema.properties) ? schema.properties : {};
    const required = Array.isArray(schema.required) ? schema.required : [];
    return Object.fromEntries(
      required
        .filter((key): key is string => typeof key === 'string')
        .map((key) => [
          key,
          record(properties[key])
            ? example(properties[key], root, depth + 1)
            : 'REPLACE_WITH_VALUE',
        ]),
    );
  }
  if (schema.type === 'array') return [];
  if (schema.type === 'boolean') return false;
  if (schema.type === 'integer' || schema.type === 'number')
    return typeof schema.minimum === 'number' ? schema.minimum : 1;
  return schema.format === 'uuid' ? 'REPLACE_WITH_REQUEST_UUID' : 'REPLACE_WITH_VALUE';
}
function request(tool: McpToolReference) {
  // This is a copyable JSON-RPC payload, never an executable action on this page.
  return JSON.stringify(
    {
      jsonrpc: '2.0',
      id: 2,
      method: 'tools/call',
      params: { name: tool.name, arguments: example(tool.input_schema, tool.input_schema) },
    },
    null,
    2,
  );
}
async function copy() {
  // Clipboard failure does not hide the selectable example or execute a tool.
  if (!selected.value) return;
  copyError.value = '';
  try {
    await navigator.clipboard.writeText(request(selected.value));
    copied.value = true;
  } catch {
    copied.value = false;
    copyError.value = 'Clipboard access is unavailable. Select and copy the example below.';
  }
}
function download() {
  // Export only public schemas and access metadata, never a credential or caller's selected grants.
  if (!document.value) return;
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(document.value, null, 2)], { type: 'application/json' }),
  );
  const anchor = globalThis.document.createElement('a');
  anchor.href = url;
  anchor.download = 'marketplace-mcp-reference.json';
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
</script>

<template>
  <section class="mcp-reference" aria-labelledby="mcp-reference-title">
    <header>
      <h2 id="mcp-reference-title" ref="heading" tabindex="-1">MCP developer reference</h2>
      <p>Connect an independent External agent to the registered Marketplace tools.</p>
    </header>
    <section class="mcp-reference-card" aria-label="Connect an external agent">
      <h3>Connect, discover, and call</h3>
      <ol>
        <li>
          Register an External agent in Settings. Select its exact domain, role and explicit
          permissions. Registration issues no credential.
        </li>
        <li>
          Generate a credential and copy it once. Send
          <code>Authorization: Bearer $AGENT_TOKEN</code> to
          <code>{{ document?.endpoint ?? '/mcp/' }}</code> using a Streamable HTTP MCP client.
        </li>
        <li>
          Initialize the MCP connection, then request <code>tools/list</code>. Discovery reflects
          selected grants; prerequisites, role, contribution settings and resource checks still
          apply at execution.
        </li>
        <li>
          Resolve stable IDs with read tools before proposing a write. Follow each tool's
          confirmation, retry and human approval requirements.
        </li>
      </ol>
      <p>
        Global catalogue reads are explicitly separate from assigned-domain operations. Application
        tokens cannot authenticate as agents. This full reference describes potential access; it
        does not grant access.
      </p>
      <details>
        <summary>Python connection example</summary>
        <p>
          Set <code>MCP_URL</code> to the Marketplace base URL with
          <code>{{ document?.endpoint ?? '/mcp/' }}</code> appended. Set <code>AGENT_TOKEN</code> to
          the issued credential. This example uses the FastMCP client and the Data Product search
          grant.
        </p>
        <pre><code>{{ connectionExample }}</code></pre>
      </details>
    </section>
    <p v-if="loading" role="status">Loading registered MCP tools…</p>
    <p v-if="error" role="alert">
      {{ error }}
      <button type="button" class="button button-secondary" @click="load">Retry reference</button>
    </p>
    <template v-if="document && !loading && !error">
      <details v-if="workflows.length" class="mcp-reference-card">
        <summary>Workflow examples</summary>
        <ul>
          <li v-for="workflow in workflows" :key="workflow.tool">
            <button type="button" class="text-link" @click="openWorkflow(workflow.tool)">
              {{ workflow.label }}
            </button>
            {{ workflow.next }}
          </li>
        </ul>
      </details>
      <div class="mcp-reference-controls">
        <label for="mcp-reference-search"
          >Search MCP tools<span class="search-control"
            ><input id="mcp-reference-search" v-model="query" type="search" /></span></label
        ><label
          ><input v-model="independentOnly" type="checkbox" /> Available to independent
          agents</label
        ><button type="button" class="button button-secondary" @click="download">
          Export MCP reference
        </button>
      </div>
      <div class="mcp-reference-layout">
        <nav aria-label="MCP tool reference">
          <p>{{ tools.length }} matching tools</p>
          <ul>
            <li v-for="tool in tools" :key="tool.name">
              <button
                type="button"
                class="text-link"
                :aria-current="selected?.name === tool.name ? 'true' : undefined"
                @click="selectTool(tool.name)"
              >
                {{ tool.name }}
              </button>
            </li>
          </ul>
          <p v-if="!tools.length">No tools match these filters.</p>
        </nav>
        <article v-if="selected" class="mcp-reference-card" :aria-label="selected.name">
          <h3 ref="toolHeading" tabindex="-1">{{ selected.name }}</h3>
          <p>Callers: {{ selected.supported_callers.join(', ') }}</p>
          <p class="mcp-reference-description">{{ selected.description }}</p>
          <p>
            Access facts below describe independent agents. Human callers follow the registered tool
            description and its existing resource policy.
          </p>
          <p v-if="!selected.supported_callers.includes('external_agent')">
            Human-session tool; unavailable to independent agents. A future registration does not
            automatically add a selectable grant.
          </p>
          <section v-for="permission in selected.permissions" :key="permission.name">
            <h4>{{ permission.business_area }} · {{ permission.action?.toUpperCase() }}</h4>
            <dl>
              <dt>Grant</dt>
              <dd>
                <code>{{ permission.name }}</code>
              </dd>
              <dt>Prerequisites</dt>
              <dd>
                {{
                  permission.required_permissions?.join(', ') ||
                  'No independent-agent grant is currently available.'
                }}
              </dd>
              <dt>Role</dt>
              <dd>
                {{
                  permission.required_roles?.join(' or ') ||
                  'No additional domain role beyond the checked service policy.'
                }}
              </dd>
              <dt>Scope</dt>
              <dd>{{ permission.scope_policy }}</dd>
              <dt>Confirmation</dt>
              <dd>{{ permission.confirmation }}</dd>
              <dt>Human approval</dt>
              <dd>
                {{
                  permission.human_approval?.join(' ') ||
                  'No separate human approval is described for this operation; resource/workflow checks remain enforced.'
                }}
              </dd>
            </dl>
          </section>
          <h4>Request example</h4>
          <p>
            Replace illustrative values using the schemas below. Examples never execute. Supply
            confirmation only after explicit caller intent.
          </p>
          <button type="button" class="button button-secondary" @click="copy">
            {{ copied ? 'Copied' : 'Copy MCP request' }}
          </button>
          <p v-if="copyError" role="alert">{{ copyError }}</p>
          <pre><code>{{ request(selected) }}</code></pre>
          <details v-if="responseExamples.length">
            <summary>Response example</summary>
            <p>Example tool output from <code>result.structuredContent</code>.</p>
            <pre
              v-for="(value, index) in responseExamples"
              :key="index"
            ><code>{{ value }}</code></pre>
          </details>
          <details>
            <summary>Input schema</summary>
            <pre><code>{{ JSON.stringify(selected.input_schema, null, 2) }}</code></pre>
          </details>
          <details>
            <summary>Output schema</summary>
            <pre><code>{{ JSON.stringify(selected.output_schema, null, 2) }}</code></pre>
          </details>
          <details>
            <summary>Protocol annotations</summary>
            <p>
              Annotations describe side effects and retries; server authorization remains
              authoritative.
            </p>
            <pre><code>{{ JSON.stringify(selected.annotations, null, 2) }}</code></pre>
          </details>
        </article>
      </div>
      <details class="mcp-reference-card">
        <summary>Supplemental capabilities and HTTP permissions</summary>
        <p>
          These are prerequisites or permissions for another transport, not callable MCP tool names.
        </p>
        <template v-for="group in document.groups" :key="group.label"
          ><section
            v-for="permission in group.permissions.filter((item) => item.transport !== 'mcp')"
            :key="permission.name"
          >
            <h4>{{ permission.label }} · {{ permission.action?.toUpperCase() }}</h4>
            <code>{{ permission.name }}</code>
            <p>{{ permission.transport }} · {{ permission.scope_policy }}</p>
          </section></template
        >
      </details>
      <section class="mcp-reference-card">
        <h3>Errors, retries, and revocation</h3>
        <p>
          Unknown or hidden tools return JSON-RPC error <code>-32602</code>. For an available tool,
          check <code>result.isError</code> and decode the JSON in its text content. Resolve invalid
          input, access denials and stale versions before retrying. Reuse a supported request key
          with identical input after uncertain success. Product draft creation is non-idempotent:
          inspect current state before retrying.
        </p>
        <p>
          Changing configuration or revoking a credential affects subsequent calls. Human ownership
          acknowledgement and Contract/Issue approval decisions remain human workflows.
          Scope-limited or incomplete results never prove enterprise-wide absence.
        </p>
        <details>
          <summary>Read the next page</summary>
          <p>
            Keep the same filters and limit. For Product search, continue when
            <code>pagination.has_more</code> is true and set <code>input.offset</code> to
            <code>pagination.offset + pagination.returned</code>. When a tool returns
            <code>next_offset</code>, pass that value directly. Stop when the tool reports the last
            page.
          </p>
        </details>
      </section>
    </template>
  </section>
</template>

<style scoped>
.mcp-reference {
  display: grid;
  gap: var(--space-5);
  min-width: 0;
}
.mcp-reference-card {
  padding: var(--space-5);
  background: var(--bg-surface);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  min-width: 0;
}
.mcp-reference-card h3 {
  overflow-wrap: anywhere;
}
.mcp-reference-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: var(--space-4);
}
.mcp-reference-controls label:first-child {
  display: grid;
  gap: var(--space-2);
}
.mcp-reference-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--space-5);
}
.mcp-reference-layout nav {
  min-width: 0;
}
.mcp-reference-layout ul {
  display: grid;
  gap: var(--space-3);
  padding-inline-start: var(--space-4);
}
.mcp-reference-layout nav button {
  text-align: start;
  overflow-wrap: anywhere;
}
.mcp-reference-description {
  white-space: pre-line;
}
.mcp-reference dd {
  margin-inline-start: 0;
  overflow-wrap: anywhere;
  margin-bottom: var(--space-3);
}
.mcp-reference dt {
  font-weight: var(--font-weight-semibold);
}
.mcp-reference pre {
  overflow: auto;
  max-width: 100%;
  padding: var(--space-4);
  background: var(--bg-subtle);
}
.mcp-reference details {
  margin-top: var(--space-3);
}
@media (width <= 48rem) {
  .mcp-reference-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
