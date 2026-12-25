import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { CollectJobsDialog } from './CollectJobsDialog'

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    const data = url === '/api/config' ? { search: { keywords: ['AI'], cities: ['北京', '上海'] } }
      : url.startsWith('/api/collection/runs') ? [] : { ok: true, cities: [] }
    return new Response(JSON.stringify(data), { status: 200 })
  }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('submits the city policy and only enables an eight hour session when explicitly selected', async () => {
  const start = vi.fn(async (_options: Record<string, unknown>) => ({ ok: true }))
  const close = vi.fn()
  render(<CollectJobsDialog open activeTask={null} onClose={close} onStart={start} />)
  await screen.findByDisplayValue('AI')
  expect(screen.getByRole('switch', { name: '持续采集' }).getAttribute('aria-checked')).toBe('false')
  fireEvent.click(screen.getByRole('switch', { name: '持续采集' }))
  expect((screen.getByLabelText('会话最长时长（小时）') as HTMLInputElement).value).toBe('8')
  fireEvent.click(screen.getByRole('button', { name: '重新采集' }))
  await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
  expect(start.mock.calls[0][0]).toMatchObject({
    platform_order: ['boss'], continuous_collection: { enabled: true, max_duration_hours: 8 },
    platforms: { boss: { cities: ['北京', '上海'], city_yield_policy: { enabled: true, warmup_minutes: 10, window_minutes: 5, min_new_jobs: 5 } } },
  })
  expect(close).toHaveBeenCalled()
})

it('full workflow hides continuous collection and submits the existing scoring behavior', async () => {
  const start = vi.fn(async (_options: Record<string, unknown>) => ({ ok: true }))
  render(<CollectJobsDialog open mode="full" activeTask={null} onClose={vi.fn()} onStart={start} />)
  await screen.findByDisplayValue('AI')
  expect(screen.queryByRole('switch', { name: '持续采集' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '开始全流程' }))
  await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
  expect(start.mock.calls[0][0].auto_score).toBe(true)
  expect(start.mock.calls[0][0].continuous_collection).toBeUndefined()
})

it('keeps full workflow BOSS-only even when every platform is configured and enabled', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
    String(input) === '/api/config' ? {
      collection: { default_order: ['zhilian', '51job', 'liepin', 'boss'] },
      platforms: Object.fromEntries(['boss', 'zhilian', '51job', 'liepin'].map(platform => [platform, { enabled: true, search: { keywords: ['工程师'], cities: ['上海'] } }])),
    } : { ok: true, cities: [] },
  ), { status: 200 })))
  const onStart = vi.fn(async (_options: Record<string, unknown>) => ({ ok: true }))
  render(<CollectJobsDialog open mode="full" activeTask={null} onClose={() => {}} onStart={onStart} />)
  await screen.findByDisplayValue('工程师')
  for (const name of ['智联招聘', '前程无忧', '猎聘']) {
    const checkbox = screen.getByRole('checkbox', { name }) as HTMLInputElement
    expect(checkbox.disabled).toBe(true)
    expect(checkbox.checked).toBe(false)
  }
  fireEvent.click(screen.getByRole('button', { name: /启动|开始/ }))
  await waitFor(() => expect(onStart).toHaveBeenCalledOnce())
  expect(onStart.mock.calls[0][0]).toMatchObject({ platform_order: ['boss'], platforms: { boss: expect.any(Object) } })
  expect(Object.keys(onStart.mock.calls[0][0].platforms as object)).toEqual(['boss'])
})

it('reorders enabled platforms past hidden disabled ones in a single click', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    const data = url === '/api/config'
      ? {
          collection: { default_order: ['boss', 'zhilian', '51job', 'liepin'] },
          search: { keywords: ['AI'], cities: ['北京'] },
          platforms: {
            boss: { enabled: true, search: { keywords: ['AI'], cities: ['北京'] } },
            zhilian: { enabled: false },
            '51job': { enabled: false },
            liepin: { enabled: true, search: { keywords: ['AI'], cities: ['北京'] } },
          },
        }
      : url.startsWith('/api/collection/runs') ? []
      : url.includes('platform=liepin') ? { ok: true, cities: [{ code: '010', name: '北京' }] }
      : { ok: true, cities: [] }
    return new Response(JSON.stringify(data), { status: 200 })
  }))
  const start = vi.fn(async (_options: Record<string, unknown>) => ({ ok: true }))
  render(<CollectJobsDialog open activeTask={null} onClose={vi.fn()} onStart={start} />)
  await screen.findByText('2. 猎聘')
  const moveUpButtons = screen.getAllByRole('button', { name: '上移' })
  fireEvent.click(moveUpButtons[1])
  expect(screen.getByText('1. 猎聘')).toBeTruthy()
  expect(screen.getByText('2. BOSS')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '重新采集' }))
  await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
  expect(start.mock.calls[0][0].platform_order).toEqual(['liepin', 'boss'])
})

it('resets continuous collection when a second platform is enabled', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    const data = url === '/api/config'
      ? {
          search: { keywords: ['AI'], cities: ['北京'] },
          platforms: {
            boss: { enabled: true, search: { keywords: ['AI'], cities: ['北京'] } },
            zhilian: { enabled: false, search: { keywords: ['AI'], cities: ['北京'] } },
          },
        }
      : url.startsWith('/api/collection/runs') ? []
      : url.includes('platform=zhilian') ? { ok: true, cities: [{ code: '530', name: '北京' }] }
      : { ok: true, cities: [] }
    return new Response(JSON.stringify(data), { status: 200 })
  }))
  const start = vi.fn(async (_options: Record<string, unknown>) => ({ ok: true }))
  render(<CollectJobsDialog open activeTask={null} onClose={vi.fn()} onStart={start} />)
  await screen.findByDisplayValue('AI')
  const continuousSwitch = screen.getByRole('switch', { name: '持续采集' })
  fireEvent.click(continuousSwitch)
  expect(continuousSwitch.getAttribute('aria-checked')).toBe('true')
  fireEvent.click(screen.getByRole('checkbox', { name: /智联招聘/ }))
  expect(continuousSwitch.getAttribute('aria-checked')).toBe('false')
  expect((continuousSwitch as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '重新采集' }))
  await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
  expect(start.mock.calls[0][0].continuous_collection).toBeUndefined()
  expect(start.mock.calls[0][0].platform_order).toEqual(['boss', 'zhilian'])
})
