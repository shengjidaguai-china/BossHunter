import { describe, expect, it } from 'vitest'
import { formatActivityTime, parseServerTimestamp } from './serverTimestamp'

describe('parseServerTimestamp', () => {
  it('treats zone-less SQLite timestamps as UTC', () => {
    expect(parseServerTimestamp('2026-12-03 08:19:00')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
    expect(parseServerTimestamp('2026-12-03T08:19:00')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
    expect(parseServerTimestamp('2026-12-03 08:19')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
  })

  it('keeps timestamps that already declare a zone', () => {
    expect(parseServerTimestamp('2026-12-03T08:19:00Z')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
    expect(parseServerTimestamp('2026-12-03T16:19:00+08:00')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
    expect(parseServerTimestamp('2026-12-03 08:19:00+00:00')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
    expect(parseServerTimestamp('2026-12-03 08:19:00Z')?.toISOString()).toBe('2026-12-03T08:19:00.000Z')
  })

  it('returns null for empty or unparsable values', () => {
    expect(parseServerTimestamp('')).toBeNull()
    expect(parseServerTimestamp('   ')).toBeNull()
    expect(parseServerTimestamp(null)).toBeNull()
    expect(parseServerTimestamp(undefined)).toBeNull()
    expect(parseServerTimestamp('not a time')).toBeNull()
  })
})

describe('formatActivityTime', () => {
  it('renders UTC input in the local timezone', () => {
    const utc = parseServerTimestamp('2026-12-03 08:19:00')!
    const pad = (part: number) => part.toString().padStart(2, '0')
    expect(formatActivityTime('2026-12-03 08:19:00')).toBe(
      `${pad(utc.getMonth() + 1)}-${pad(utc.getDate())} ${pad(utc.getHours())}:${pad(utc.getMinutes())}`,
    )
  })

  it('formats a known instant consistently with the local clock', () => {
    const local = new Date(2026, 11, 3, 16, 19)
    const iso = local.toISOString()
    expect(formatActivityTime(iso)).toBe('12-03 16:19')
  })

  it('returns an empty string when the timestamp is missing', () => {
    expect(formatActivityTime('')).toBe('')
    expect(formatActivityTime(undefined)).toBe('')
  })
})
