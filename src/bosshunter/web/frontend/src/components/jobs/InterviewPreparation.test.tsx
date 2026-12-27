import { afterEach, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { Job } from '@/hooks/useDashboard'
import { InterviewPreparation } from './InterviewPreparation'

afterEach(cleanup)

it('uses semantic surface and foreground tokens for the workbench address input', () => {
  const job = { id: 'j1', title: '工程师', company: '测试公司', city: '北京', salary: '20-30K', education: '本科', jd: '岗位描述' } as unknown as Job
  render(<InterviewPreparation job={job} />)
  fireEvent.click(screen.getByRole('button', { name: '准备面试' }))
  const input = screen.getByLabelText(/本地面试工作台地址/)
  expect(input.className).toContain('bg-surface')
  expect(input.className).toContain('text-foreground')
  expect(input.className).not.toContain('bg-white')
})
