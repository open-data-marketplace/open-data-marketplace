import type { User } from '../../services/auth'

export function userName(user: Pick<User, 'firstname' | 'lastname' | 'username'>) {
  return [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username
}

export function formatDate(value: string) {
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? `${value}T00:00:00`
    : /(?:Z|[+-]\d{2}:\d{2})$/.test(value)
      ? value
      : `${value}Z`
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(date))
}
