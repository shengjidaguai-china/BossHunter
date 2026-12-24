import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { formatActivityTime } from '@/lib/serverTimestamp'
import type { Job } from '@/hooks/useDashboard'
import { RecycleBinPanel } from './RecycleBinPanel'

afterEach(cleanup)

it('renders localized status labels and formatted local deletion times', () => {
  const rawDeletedAt = '2026-12-03 08:19:00'
  const jobs = [
    { id: 'j1', company: '测试公司', title: 'AI 工程师', status: 'skipped', deleted_at: rawDeletedAt },
    { id: 'j2', company: '另一家', title: '后端工程师', status: 'pending', deleted_at: null },
  ] as unknown as Job[]

  render(
    <RecycleBinPanel
      jobs={jobs}
      selectedIds={[]}
      loading={false}
      onToggleSelected={vi.fn()}
      onSelectAll={vi.fn()}
      onRestore={vi.fn()}
      onPermanentDelete={vi.fn()}
    />,
  )

  expect(screen.getByText('已跳过')).toBeTruthy()
  expect(screen.queryByText('skipped')).toBeNull()
  expect(screen.getByText('待评分')).toBeTruthy()

  const formatted = formatActivityTime(rawDeletedAt)
  const timeCell = screen.getByText(formatted)
  expect(timeCell.getAttribute('title')).toBe(rawDeletedAt)
  expect(screen.getByText('-')).toBeTruthy()
})
