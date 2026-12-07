export interface ConnectorAuthenticationMode {
  code: string
  label: string
  credential_kind: "username_password" | "token" | "none"
}
