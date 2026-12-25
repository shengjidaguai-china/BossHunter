import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ScoreTraceDrawer } from './ScoreTraceDrawer'

const jsonResponse = (data: unknown, status = 200) => new Response(JSON.stringify(data), {
  status,
  headers: { 'Content-Type': 'application/json' },
})

const availableTrace = {
  job_id: 'job-123',
  state: 'available',
  trace: {
    schema_version: 1,
    role_summary: '负责产品交付',
    components: {
      core_duties: { score: 34, max_score: 40, evidence: '有完整交付经历' },
      hard_requirements: { score: 12, max_score: 15, evidence: '缺 Linux 部署' },
    },
    raw_score: 82,
    final_score: 55,
    caps: ['technical_required'],
    hard_gaps: ['缺少 Linux 私有化部署经历'],
    summary_reason: '产品交付经验匹配，但有硬技术缺口',
    missing: 'Linux 部署',
    review_status: 'initial',
  },
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('ScoreTraceDrawer', () => {
  it('renders nothing when no job is selected', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    render(<ScoreTraceDrawer jobId={null} onClose={vi.fn()} />)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('loads and displays the read-only score trace breakdown', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(availableTrace))
    vi.stubGlobal('fetch', fetchMock)
    render(<ScoreTraceDrawer jobId="job-123" company="示例公司" title="产品经理" onClose={vi.fn()} />)
    expect(await screen.findByText('产品交付经验匹配，但有硬技术缺口')).toBeTruthy()
    expect(fetchMock).toHaveBeenCalledWith('/api/jobs/job-123/score-trace', expect.any(Object))
    expect(screen.getByText('原始分 82')).toBeTruthy()
    expect(screen.getByText('最终分 55')).toBeTruthy()
    expect(screen.getByText('核心职责')).toBeTruthy()
    expect(screen.getByText('34 / 40')).toBeTruthy()
    expect(screen.getByText('有完整交付经历')).toBeTruthy()
    expect(screen.getByText('技术硬性要求封顶')).toBeTruthy()
    expect(screen.getByText('缺少 Linux 私有化部署经历')).toBeTruthy()
    expect(screen.getByText('缺失信息：Linux 部署')).toBeTruthy()
  })

  it('explains states without a structured trace', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ job_id: 'job-1', state: 'legacy_missing' })))
    render(<ScoreTraceDrawer jobId="job-1" onClose={vi.fn()} />)
    expect(await screen.findByText('该岗位是历史评分，没有留存结构化评分依据。')).toBeTruthy()
  })

  it('shows a readable error when the job is not found', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ error: 'job_not_found' }, 404)))
    render(<ScoreTraceDrawer jobId="missing" onClose={vi.fn()} />)
    expect((await screen.findByRole('alert')).textContent).toBe('岗位不存在')
  })

  it('closes on button click and Escape', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ job_id: 'job-1', state: 'prefilter_only' })))
    const onClose = vi.fn()
    render(<ScoreTraceDrawer jobId="job-1" onClose={onClose} />)
    await screen.findByText('该岗位在预筛阶段停止，未生成 AI 评分依据。')
    fireEvent.click(screen.getByRole('button', { name: '关闭' }))
    expect(onClose).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
