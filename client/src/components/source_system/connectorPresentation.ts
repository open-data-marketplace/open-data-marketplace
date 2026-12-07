import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'

interface ConnectorPresentation {
  usernameLabel?: string
  usernamePlaceholder?: string
  category: string
  description: string
  connectionDescription: string
  advancedDescription: string
  primaryOptions: readonly string[]
  tips: readonly string[]
}

// Visual guidance never defines connection defaults, validation or discovery capabilities.
const presentations: Record<string, ConnectorPresentation> = {
  soda: {
    usernameLabel: 'API Key ID',
    usernamePlaceholder: 'Enter your Soda API Key ID',
    category: 'Data quality platform',
    description: 'Connect to Soda Data Cloud to import quality evaluations for mapped catalogs.',
    connectionDescription: 'Provide the connection details for your Soda Data Cloud account.',
    advancedDescription: 'Configure the connection and scheduled quality imports.',
    primaryOptions: [],
    tips: [
      'For https://cloud.soda.io/, enter cloud.soda.io as the hostname and use port 443.',
      'Generate API keys in Soda Cloud under Profile > API Keys. Enter the ID and secret in their separate fields.',
      'After saving the connection, use the Catalog mapping tab to select and validate the catalogs to include in quality scans.',
    ],
  },
  postgresql: {
    category: 'Open source relational database',
    description: 'Discover tables, views and columns in your PostgreSQL database.',
    connectionDescription: 'Provide the connection details for your PostgreSQL database.',
    advancedDescription: 'Schemas, timeouts, SSL mode, and other connector options.',
    primaryOptions: [],
    tips: [
      'Use a read-only account with access to the database you want to discover.',
      'Configure the exact schemas to include under Advanced options. Leave the selection empty for all accessible user schemas.',
    ],
  },
  mysql: {
    category: 'Relational database',
    description: 'Discover databases, tables, views and columns through your MySQL connection.',
    connectionDescription: 'Provide the connection details for your MySQL server.',
    advancedDescription: 'Timeout, character set, SSL mode, and certificate verification.',
    primaryOptions: [],
    tips: [
      'Use an account authorized to read the metadata you need.',
      'Select a database, or leave it empty to discover all accessible non-system databases.',
    ],
  },
  mongodb: {
    category: 'Document database',
    description:
      'Discover collections, views, indexes and field structure in one MongoDB database.',
    connectionDescription: 'Configure access to your MongoDB deployment.',
    advancedDescription:
      'Collection scope, TLS certificates, timeouts, and optional document sampling.',
    primaryOptions: ['auth_source', 'replica_set', 'srv', 'tls'],
    tips: [
      'Set the authentication database and replica set when required by your deployment.',
      'Document sampling is optional. Metadata-only mode does not sample documents; enable bounded sampling deliberately under Advanced options.',
    ],
  },
  unity_catalog: {
    category: 'Databricks data and AI governance catalog',
    description:
      'Discover Unity Catalog catalogs, schemas, tables and columns through the REST API.',
    connectionDescription: 'Configure access to Databricks Unity Catalog.',
    advancedDescription: 'Optional stored view definitions.',
    primaryOptions: ['protocol'],
    tips: [
      'Use the workspace hostname and the authentication method required by your REST endpoint.',
      'After testing, continue to mapping to decide which catalogs to include and assign their Data Domains.',
      'Anonymous access and plain HTTP are for an explicitly configured local server.',
    ],
  },
  oracle: {
    category: 'Relational database',
    description:
      'Discover accessible Oracle tables, views and columns within a service and selected owners.',
    connectionDescription: 'Configure access to your Oracle database service.',
    advancedDescription: 'Owners, connection and call timeouts, and view definitions.',
    primaryOptions: [],
    tips: [
      'Enter an Oracle service name, not a SID.',
      'Use exact owner names under Advanced options. Discovery is limited to objects accessible to your reader.',
    ],
  },
  mariadb: {
    category: 'Open source relational database',
    description: 'Discover tables, views and columns in one MariaDB database.',
    connectionDescription: 'Configure access to your MariaDB database.',
    advancedDescription: 'Timeouts, TLS certificates, SSL mode, and view definitions.',
    primaryOptions: [],
    tips: [
      'Select one database for this source; MariaDB database and schema names refer to the same namespace.',
      'Use an approved certificate path on the API and worker hosts when a custom TLS certificate is required.',
    ],
  },
  duckdb: {
    category: 'Remote analytical database',
    description: 'Discover remote catalogs, schemas, tables and columns over the Quack protocol.',
    connectionDescription: 'Connect to a running DuckDB service over Quack.',
    advancedDescription: 'Schema selection, HTTP timeout, and optional view definitions.',
    primaryOptions: ['tls', 'ssl_fingerprint'],
    tips: [
      'Enter a remote service address, not a database file path. Marketplace does not open or copy DuckDB files.',
      'Keep TLS enabled. Plain HTTP is only supported when explicitly selected for localhost.',
    ],
  },
  odbc: {
    category: 'ODBC metadata connector',
    description: 'Discover tables, views and columns reported by the configured ODBC driver.',
    connectionDescription: 'Use a DSN configured on the Marketplace API and scan worker.',
    advancedDescription: 'Limit discovery to exact schema names when the driver reports schemas.',
    primaryOptions: [],
    tips: [
      'Configure the driver, server address and TLS settings in the DSN.',
      'Unseen Assets are retained because a driver may return only part of its inventory.',
    ],
  },
  sql_server: {
    category: 'SQL Server and Azure SQL database',
    description:
      'Discover schemas, tables, views and columns within one SQL Server or Azure SQL database.',
    connectionDescription: 'Configure access to your SQL Server or Azure SQL database.',
    advancedDescription: 'Schemas, timeouts, and optional view definitions.',
    primaryOptions: ['encrypt', 'trust_server_certificate'],
    tips: [
      'Select one database and an account authorized to read its metadata.',
      'Keep certificate verification enabled. Trusting a server certificate is intended only for local or self-signed servers.',
    ],
  },
}

export function connectorPresentation(profile?: ConnectorConfiguration): ConnectorPresentation {
  // Future server-provided connectors remain usable with a deliberate neutral identity.
  return (
    presentations[profile?.code ?? ''] ?? {
      category: 'Metadata connector',
      description: 'Discover technical metadata using this connector.',
      connectionDescription: 'Provide the connection details required by this connector.',
      advancedDescription: 'Additional settings declared by the selected connector.',
      primaryOptions: [],
      tips: ['Use an account authorized to read the metadata you want to discover.'],
    }
  )
}
