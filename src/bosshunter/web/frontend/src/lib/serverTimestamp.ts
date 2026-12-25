/**
 * Parse a timestamp coming from the local BossHunter API.
 *
 * SQLite `CURRENT_TIMESTAMP` stores UTC as `YYYY-MM-DD HH:MM:SS` with no zone,
 * and the API passes that string through unchanged. `new Date()` treats a
 * zone-less string as *local* time, which shifted every dashboard time by the
 * local UTC offset (issue #339). Treat zone-less values as UTC and leave fully
 * specified values (with `Z` or an offset) to the platform parser.
 */
const ZONE_LESS = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/

export function parseServerTimestamp(value: string | null | undefined): Date | null {
  const trimmed = (value ?? '').trim()
  if (!trimmed) return null
  const iso = trimmed.replace(/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})/, '$1T$2')
  const normalized = ZONE_LESS.test(trimmed) ? `${iso}Z` : iso
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatActivityTime(value: string | null | undefined): string {
  const date = parseServerTimestamp(value)
  if (!date) return ''
  const pad = (part: number) => part.toString().padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
