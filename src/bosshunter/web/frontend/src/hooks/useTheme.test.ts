import { afterEach, expect, it } from 'vitest'
import { renderHook } from '@testing-library/react'
import { resolveIsDark, useTheme } from './useTheme'

const originalMatchMedia = window.matchMedia

afterEach(() => {
  Object.defineProperty(window, 'matchMedia', { configurable: true, value: originalMatchMedia })
  localStorage.clear()
})

it('handles missing window.matchMedia without throwing', () => {
  Object.defineProperty(window, 'matchMedia', { configurable: true, value: undefined })
  expect(resolveIsDark('system')).toBe(false)
  const { result } = renderHook(() => useTheme())
  expect(result.current.mode).toBe('system')
})
