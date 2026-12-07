import type { ConnectorAuthenticationMode } from '../../services/generated/connector_authentication_mode'
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'
import type { ConnectorOptionField } from '../../services/generated/connector_option_field'
import type { SourceSystemConnectionTest } from '../../services/generated/source_system_connection_test'

// Editable namespace lists stay as text until converted to the connection API's array values.
export type OptionValues = Record<string, string | number | boolean | null>

// Aliases share the server's adapter profile while keeping their own display name.
export function resolveConnectorProfile(
  profiles: ConnectorConfiguration[] | undefined,
  sourceType: string,
) {
  const profile = profiles?.find((item) => item.source_types.includes(sourceType))
  const choice = profile?.source_type_choices?.find((item) => item.value === sourceType)
  return profile && choice ? { ...profile, name: choice.label } : profile
}

// Older profiles declare a single credential kind and still use the same editor.
export function connectorAuthenticationModes(
  profile: ConnectorConfiguration | undefined,
): ConnectorAuthenticationMode[] {
  if (!profile) return []
  if (profile.authentication_modes?.length) return profile.authentication_modes
  const kind = profile.credential_kind ?? 'username_password'
  return [
    {
      code: kind,
      label: kind === 'token' ? 'Authentication token' : 'Username and password',
      credential_kind: kind,
    },
  ]
}

// Each new draft starts from the profile's declared inputs and defaults.
export function defaultConnectorOptions(
  fields: ConnectorOptionField[],
  nativeUnity: boolean,
): OptionValues {
  const defaults = Object.fromEntries(
    fields.map((field) => [
      field.key,
      field.default ?? (['schemas', 'names', 'text', 'select'].includes(field.kind) ? '' : false),
    ]),
  )
  return nativeUnity ? { ...defaults, protocol: 'https', sql_enrichment_enabled: true } : defaults
}

// Stored settings supplement the defaults without returning stored credentials to the editor.
export function restoreConnectorOptions(
  profile: ConnectorConfiguration | undefined,
  storedOptions: NonNullable<SourceSystemConnectionTest['connection_options_json']>,
  nativeUnity: boolean,
) {
  // Profile fields use dynamic keys, even when the stored API payload has an adapter-specific type.
  const stored = storedOptions as Record<string, unknown>
  const options: OptionValues = {}
  for (const field of profile?.option_fields ?? []) {
    const value = stored[field.key]
    if (Array.isArray(value)) options[field.key] = value.join('\n')
    else if (isOptionScalar(value)) options[field.key] = value
  }
  if (profile?.code === 'unity_catalog') {
    options.scan_all_catalogs = stored.scan_all_catalogs === true
    for (const [key, value] of Object.entries(stored)) {
      if (key.startsWith('sql_') && isOptionScalar(value)) options[key] = value
    }
    if (nativeUnity) options.sql_enrichment_enabled = true
    options.import_runtime_lineage = stored.import_runtime_lineage === true
    options.sql_warehouse_id =
      typeof stored.sql_warehouse_id === 'string' ? stored.sql_warehouse_id : ''
  }
  const authentication = profile?.authentication_option
    ? stored[profile.authentication_option]
    : undefined
  return {
    options,
    authentication: typeof authentication === 'string' ? authentication : undefined,
    requestRate:
      typeof stored.request_starts_per_second === 'number' ? stored.request_starts_per_second : '',
  }
}

// Only scalar values have corresponding controls in the profile editor.
function isOptionScalar(value: unknown): value is string | number | boolean {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
}

// Verify the profile's numeric limits and TLS-dependent options before testing the draft.
export function connectorOptionsValid(
  fields: ConnectorOptionField[],
  options: OptionValues,
  sslMode: string,
) {
  return fields.every(
    (field) =>
      (field.kind !== 'number' ||
        (Number.isInteger(options[field.key]) &&
          Number(options[field.key]) >= (field.minimum ?? 0) &&
          Number(options[field.key]) <= (field.maximum ?? Infinity))) &&
      (!field.required_ssl_modes?.includes(sslMode) || !!options[field.key]),
  )
}

// Preserve the spelling of exact schema names and the API's null convention for empty text.
function serializeDeclaredFields(fields: ConnectorOptionField[], options: OptionValues) {
  return Object.fromEntries(
    fields.map((field) => {
      const value = options[field.key]
      if (['schemas', 'names'].includes(field.kind))
        return [
          field.key,
          String(value ?? '')
            .split('\n')
            .filter((name) => name.length > 0),
        ]
      return [field.key, field.kind === 'text' && !value ? null : value]
    }),
  )
}

// Keep provider-specific API details with the profile conversions used by both Save and Test.
export function serializeConnectorOptions(
  profile: ConnectorConfiguration | undefined,
  options: OptionValues,
  state: {
    authentication: string
    requestRate: string | number
    databricks: boolean
    nativeUnity: boolean
  },
): SourceSystemConnectionTest['connection_options_json'] {
  // Omitting Soda options keeps credential saves independent of catalog selection.
  if (profile?.code === 'soda') return undefined
  const settings = {
    ...serializeDeclaredFields(profile?.option_fields ?? [], options),
    ...(profile?.authentication_option
      ? { [profile.authentication_option]: state.authentication }
      : {}),
  }
  if (profile?.code !== 'unity_catalog') return settings

  // Only a supported Databricks endpoint receives the selected warehouse.
  const sql =
    state.databricks || state.nativeUnity
      ? {
          ...Object.fromEntries(
            Object.entries(options).filter(
              ([key]) => key.startsWith('sql_') && key !== 'sql_warehouse_id',
            ),
          ),
          import_runtime_lineage: state.databricks && !!options.import_runtime_lineage,
          sql_warehouse_id: state.databricks
            ? String(options.sql_warehouse_id ?? '').trim() || null
            : null,
        }
      : {}
  return {
    ...sql,
    ...(state.requestRate !== '' ? { request_starts_per_second: Number(state.requestRate) } : {}),
    scan_all_catalogs: options.scan_all_catalogs === true,
    ...settings,
  }
}
