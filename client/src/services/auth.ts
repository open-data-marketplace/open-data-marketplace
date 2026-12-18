import { anonymousVisitor, requestSignIn } from './accessState'
import type { ManagedUserPage } from './generated/managed_user_page'
import type { ManagedTechnicalResponsibility } from './generated/managed_technical_responsibility'
import type { ManagedUserResponse } from './generated/managed_user_response'
import type { AuthProviders } from './generated/auth_providers'
import type { UserOwnerOptionsPage } from './generated/user_owner_options_page'
import type { UserDomainResponsibilitySummary } from './generated/user_domain_responsibility_summary'
import type { AuthenticatedUser } from './generated/authenticated_user'
import type { StartPagePreference } from './generated/start_page_preference'
import type { UserUpdate } from './generated/user_update'
import type { UserStatusUpdate } from './generated/user_status_update'
import type { UserIdentity } from './generated/user_identity'
import type { LoginRequest } from './generated/login_request'
import type { RegisterRequest } from './generated/register_request'

export type { UserIdentity } from './generated/user_identity'

export type User = AuthenticatedUser
export type ManagedUser = ManagedUserResponse
export type UserDomainResponsibility = UserDomainResponsibilitySummary

export const USER_ROLE_LABELS: Record<User['role'], string> = {
  guest: 'Guest',
  admin: 'Administrator',
  central_data_steward: 'Central Data Steward',
}
// Directory filters show existing technical assignments independently of platform roles.
export const TECHNICAL_ROLE_LABELS: Record<ManagedTechnicalResponsibility['role'], string> = {
  data_custodian: 'Data Custodian',
  data_engineer: 'Data Engineer',
  application_domain_owner: 'Application Domain Owner',
  application_owner: 'Application Owner',
}
export type TechnicalResponsibilityRole = ManagedTechnicalResponsibility['role']
export function canReadMaturity(user: User | undefined): boolean {
  // Central management access is explicit, never inferred from domain responsibilities.
  return Boolean(
    user && !user.is_disabled && (user.role === 'admin' || user.role === 'central_data_steward'),
  )
}
export const DOMAIN_RESPONSIBILITY_LABELS: Record<UserDomainResponsibility['role'], string> = {
  steward: 'Steward',
  lead_data_steward: 'Lead Data Steward',
  data_domain_owner: 'Data Domain Owner',
}
export const DOMAIN_RESPONSIBILITY_DESCRIPTIONS: Record<UserDomainResponsibility['role'], string> =
  {
    steward: 'Responsible for data stewardship within the domain.',
    lead_data_steward: 'Coordinates data stewardship activities across the domain.',
    data_domain_owner: 'Accountable for governance, quality and value in the domain.',
  }
// Authentication fields follow the same OpenAPI source as catalogue writes.
export type LoginData = LoginRequest
export type RegisterData = RegisterRequest

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message)
  }
}

const authenticationRequiredListeners = new Set<() => void>()
let authenticationGeneration = 0

const resourceNotFoundListeners = new Set<{
  paths: readonly string[]
  notify: () => void
}>()

export function onResourceNotFound(paths: readonly string[], notify: () => void): () => void {
  // A page watches only its own primary reads, never a missing related record or failed action.
  const listener = { paths, notify }
  resourceNotFoundListeners.add(listener)
  return () => resourceNotFoundListeners.delete(listener)
}

export function onAuthenticationRequired(listener: () => void): () => void {
  // The application owns recovery UI; services only announce a rejected session.
  authenticationRequiredListeners.add(listener)
  return () => authenticationRequiredListeners.delete(listener)
}

let accessPaused = false

export function pauseSessionRequests(paused: boolean) {
  // An editor awaiting identity verification may stay mounted, but cannot start protected work.
  if (paused) authenticationGeneration++
  accessPaused = paused
}

export async function apiFetch(path: string, options: RequestInit): Promise<Response> {
  // A response from before a successful sign-in must not expire the replacement session.
  const generation = authenticationGeneration
  // Capture the mounted page before the request; a later arrival cannot inherit an old failure.
  const missingListeners = [...resourceNotFoundListeners].filter((listener) =>
    listener.paths.includes(path.split('?')[0] ?? path),
  )
  // Preserve caller headers, including revision preconditions, when adding CSRF intent.
  const headers =
    options.headers instanceof Headers || Array.isArray(options.headers)
      ? Object.fromEntries(options.headers)
      : { ...options.headers }
  if (options.method && !['GET', 'HEAD', 'OPTIONS'].includes(options.method)) {
    headers['X-Marketplace-CSRF'] = '1'
  }
  // Approved anonymous reads use explicit backend projections; authenticated endpoints stay unchanged.
  const bootstrap = /^\/(?:config\/public|auth\/)/.test(path)
  if (accessPaused && !bootstrap) throw new ApiError('Verify your session before continuing.', 503)
  const publicBatch = path.split('?')[0] === '/classifications/effective/batch'
  if (
    anonymousVisitor.value &&
    !bootstrap &&
    options.method &&
    !['GET', 'HEAD', 'OPTIONS'].includes(options.method) &&
    !publicBatch
  ) {
    requestSignIn()
    throw new ApiError('Sign in to contribute to Marketplace.', 401)
  }
  const endpoint = anonymousVisitor.value && !bootstrap ? `/public${path}` : path
  const response = await fetch(`/api${endpoint}`, {
    ...options,
    headers,
    credentials: 'same-origin',
  })
  if (
    response.status === 401 &&
    !options.signal?.aborted &&
    !accessPaused &&
    generation === authenticationGeneration &&
    !['/auth/login', '/auth/register', '/auth/logout'].includes(path)
  ) {
    for (const listener of authenticationRequiredListeners) listener()
  }
  if (
    response.status === 404 &&
    (options.method ?? 'GET') === 'GET' &&
    generation === authenticationGeneration &&
    !options.signal?.aborted
  ) {
    for (const listener of missingListeners) {
      if (resourceNotFoundListeners.has(listener)) listener.notify()
    }
  }
  return response
}

export async function request<T>(
  path: string,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  body?: unknown,
  headers?: Record<string, string>,
  signal?: AbortSignal,
): Promise<T> {
  const response = await apiFetch(path, {
    method,
    headers:
      body === undefined && !headers
        ? undefined
        : {
            ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
            ...headers,
          },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
    ...(signal ? { signal } : {}),
  })

  if (!response.ok) {
    const data: { detail?: unknown } | null = await response.json().catch(() => null)
    const detail = data?.detail
    let message = 'Something went wrong. Please try again.'
    if (typeof detail === 'string') message = detail
    else if (Array.isArray(detail)) {
      // Validation failures explain rejected fields without displaying submitted account data.
      const messages = detail.flatMap((issue: unknown) => {
        if (
          !issue ||
          typeof issue !== 'object' ||
          !('msg' in issue) ||
          typeof issue.msg !== 'string'
        )
          return []
        return [issue.msg.replace(/^Value error, /, '').trim()]
      })
      message = messages.filter(Boolean).join(' ') || message
    } else if (
      detail &&
      typeof detail === 'object' &&
      'message' in detail &&
      typeof detail.message === 'string'
    )
      message = detail.message
    throw new ApiError(message, response.status, data?.detail)
  }

  return (response.status === 204 ? undefined : await response.json()) as T
}

export const getCurrentUser = () => request<User>('/auth/me', 'GET')
// Bootstrap distinguishes no session (null) from rejected credentials (401).
export const getOptionalSession = (signal?: AbortSignal) =>
  request<User | null>('/auth/session', 'GET', undefined, undefined, signal)
// Save the signed-in account's destination without modifying profile settings.
export const saveStartPage = (preference: StartPagePreference) =>
  request<User>('/auth/preferences/start-page', 'PUT', preference)
export async function getUserIdentities(ids: readonly (number | null | undefined)[]) {
  // Fetch only referenced people, with bounded batches even on larger catalogue overview pages.
  const unique = [...new Set(ids.filter((id): id is number => typeof id === 'number' && id > 0))]
  const identities: UserIdentity[] = []
  for (let offset = 0; offset < unique.length; offset += 100) {
    const params = new URLSearchParams()
    for (const id of unique.slice(offset, offset + 100)) params.append('ids', String(id))
    identities.push(...(await request<UserIdentity[]>(`/users/identities?${params}`, 'GET')))
  }
  return identities
}
export const searchUserOwnerOptions = (search: string, signal?: AbortSignal) => {
  const params = new URLSearchParams({ search, limit: '20', active: 'true' })
  return request<UserOwnerOptionsPage>(
    `/users/search?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function listManagedUsers(
  options: {
    offset: number
    limit: number
    search?: string
    role?: User['role']
    technicalRole?: TechnicalResponsibilityRole
    domainId?: number
    accountStatus?: 'active' | 'disabled'
  },
  signal?: AbortSignal,
) {
  // Send page and filter state to the server instead of downloading the entire workforce.
  const params = new URLSearchParams({
    offset: String(options.offset),
    limit: String(options.limit),
  })
  if (options.search) params.set('search', options.search)
  if (options.role) params.set('role', options.role)
  if (options.technicalRole) params.set('technical_role', options.technicalRole)
  if (options.domainId) params.set('domain_id', String(options.domainId))
  if (options.accountStatus) params.set('account_status', options.accountStatus)
  return request<ManagedUserPage>(`/admin/users?${params}`, 'GET', undefined, undefined, signal)
}
export const deleteUser = (id: number) => request<void>(`/users/${id}`, 'DELETE')
export const setUserDisabled = (id: number, isDisabled: boolean) =>
  // Suspension changes access only; ownership and profile fields stay with the account.
  request<User>(`/users/${id}/status`, 'PATCH', {
    is_disabled: isDisabled,
  } satisfies UserStatusUpdate)
export const updateUser = (id: number, data: UserUpdate) =>
  request<User>(`/users/${id}`, 'PUT', data)
export async function login(data: LoginData): Promise<User> {
  // Successful authentication replaces the lifetime of any earlier session requests.
  const user = await request<User>('/auth/login', 'POST', data)
  authenticationGeneration++
  return user
}
export async function register(data: RegisterData): Promise<User> {
  // Registration also establishes a new authenticated session.
  const user = await request<User>('/auth/register', 'POST', data)
  authenticationGeneration++
  return user
}
export async function logout(): Promise<void> {
  // Ignore outstanding responses from the session once its logout is confirmed.
  await request<void>('/auth/logout', 'POST')
  authenticationGeneration++
}

// Login-method metadata contains no identity-provider credentials.
export const getAuthProviders = () => request<AuthProviders>('/auth/providers', 'GET')
