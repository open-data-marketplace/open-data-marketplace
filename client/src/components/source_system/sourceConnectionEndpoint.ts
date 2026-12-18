import type { SourceSystemConnectionTest } from '../../services/sourceSystems'

type Endpoint = Pick<SourceSystemConnectionTest, 'host' | 'port' | 'database_name'>

export function sourceConnectionEndpoint(
  odbc: boolean,
  connection: { host: string; port: number; database_name: string },
): { error: string; payload: Endpoint } {
  // A named DSN resolves the database on the server. Hidden network fields never override it.
  const host = connection.host.trim()
  if (odbc) {
    return {
      error:
        !host || /^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$/.test(host)
          ? ''
          : 'Enter a DSN of up to 32 letters, digits, dots, underscores or hyphens.',
      payload: { host, port: 1, database_name: null },
    }
  }
  // Other connectors accept a host rather than a full URL.
  return {
    error:
      !host || /^[^\s/@?#]+$/.test(host)
        ? ''
        : 'Enter a hostname or IP address without a URL scheme, path or spaces.',
    payload: {
      host,
      port: connection.port,
      database_name: connection.database_name.trim() || null,
    },
  }
}
