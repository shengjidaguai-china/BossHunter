import { afterEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import App from './App'

vi.mock('./pages/DashboardPage', () => ({ default: () => <div>dashboard</div> }))
vi.mock('./pages/ConfigPage', () => ({ default: () => <div>config</div> }))
vi.mock('./components/onboarding/OnboardingTour', () => ({ OnboardingTour: () => null }))
vi.mock('./components/layout/ThemeToggle', () => ({ ThemeToggle: () => null }))

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('resets mobileOpen when the viewport widens to desktop', () => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 })
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ count: 0 }), { status: 200 })))

  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: '打开导航' }))
  expect(document.getElementById('main-navigation')?.getAttribute('data-mobile-open')).toBe('true')

  act(() => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1280 })
    window.dispatchEvent(new Event('resize'))
  })
  expect(document.getElementById('main-navigation')?.getAttribute('data-mobile-open')).toBe('false')
})
