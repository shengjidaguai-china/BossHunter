import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Sidebar } from './Sidebar'

afterEach(cleanup)

describe('Sidebar', () => {
  it('keeps navigation and GitHub accessible when collapsed and expands from the logo', () => {
    const onToggle = vi.fn()
    const onNavigate = vi.fn()
    render(
      <MemoryRouter>
        <Sidebar collapsed pendingReplies={2} onToggle={onToggle} onNavigate={onNavigate} />
      </MemoryRouter>,
    )
    fireEvent.click(screen.getByRole('button', { name: '展开导航' }))
    expect(onToggle).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('link', { name: '岗位池' }))
    expect(onNavigate).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('link', { name: 'BossHunter GitHub' }).querySelector('svg')).not.toBeNull()
    expect(screen.getByLabelText('有待处理事项')).not.toBeNull()
  })

  it('provides a collapse button in the expanded navigation', () => {
    const onToggle = vi.fn()
    render(<MemoryRouter><Sidebar pendingReplies={0} onToggle={onToggle} /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: '收起导航' }))
    expect(onToggle).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: '收起导航' }).getAttribute('aria-expanded')).toBe('true')
  })

  it('keeps the previous pending reply badge when a subsequent poll fails', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ count: 3 }), { status: 200 }))
      .mockResolvedValueOnce(new Response('error', { status: 500 }))
    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<MemoryRouter><Sidebar onToggle={vi.fn()} /></MemoryRouter>)
      await vi.waitFor(() => expect(screen.getByLabelText('有待处理事项')).not.toBeNull())
      await vi.advanceTimersByTimeAsync(30000)
      expect(screen.getByLabelText('有待处理事项')).not.toBeNull()
    } finally {
      vi.useRealTimers()
      vi.unstubAllGlobals()
    }
  })
})
