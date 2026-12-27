import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { RecentActivity } from './RecentActivity'
import type { HistoryItem } from '@/hooks/useDashboard'

afterEach(cleanup)

function item(overrides: Partial<HistoryItem>): HistoryItem {
  return {
    id: 1,
    job_id: 'job-1',
    action: 'sent',
    detail: '',
    created_at: '2026-12-24 08:00:00',
    company: '示例公司',
    title: '示例岗位',
    ...overrides,
  } as HistoryItem
}

describe('RecentActivity', () => {
  it('renders Chinese labels for actions without their own local copy', () => {
    render(<RecentActivity data={[item({ action: 'greeting_selected' }), item({ id: 2, action: 'status_changed' })]} />)
    expect(screen.getByText('已选招呼语')).toBeTruthy()
    expect(screen.getByText('手动修改状态')).toBeTruthy()
    // Raw backend codes must not leak into the dashboard.
    expect(screen.queryByText('greeting_selected')).toBeNull()
    expect(screen.queryByText('status_changed')).toBeNull()
  })

  it('keeps the neutral badge style for actions that have no badge variant', () => {
    render(<RecentActivity data={[item({ action: 'greeting_selected' })]} />)
    const badge = screen.getByText('已选招呼语')
    expect(badge.className).toContain('bg-secondary')
  })

  it('shows the empty state when there is no activity', () => {
    render(<RecentActivity data={[]} />)
    expect(screen.getByText('暂无活动记录')).toBeTruthy()
  })
})
