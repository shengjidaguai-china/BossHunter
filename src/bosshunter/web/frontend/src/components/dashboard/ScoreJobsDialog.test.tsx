import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ScoreJobsDialog } from './ScoreJobsDialog'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('ScoreJobsDialog progress polling', () => {
  it('refreshes an active run and stops polling when the dialog closes', async () => {
    vi.useFakeTimers()
    let completed = 1
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input) === '/api/scoring/runs'
        ? [{ id: 'run-1', status: 'running', remaining_job_ids: ['a', 'b'], progress: { ai_total: 4, ai_completed: completed } }]
        : { eligible_jobs: 0 }
    ), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const props = { selectedJobIds: [], onClose: vi.fn(), onStart: vi.fn() }
    const { rerender } = render(<ScoreJobsDialog open {...props} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('25')
    completed = 2
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('50')
    rerender(<ScoreJobsDialog open={false} {...props} />)
    const calls = fetchMock.mock.calls.length
    await act(async () => { await vi.advanceTimersByTimeAsync(6000) })
    expect(fetchMock.mock.calls.length).toBe(calls)
  })

  it('ignores stale preview responses when scope changes rapidly', async () => {
    let resolveFirst!: (value: Response) => void
    let previewCall = 0
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      if (String(input) === '/api/scoring/preview') {
        previewCall += 1
        if (previewCall === 1) {
          return new Promise<Response>(resolve => { resolveFirst = resolve })
        }
        return Promise.resolve(new Response(JSON.stringify({ eligible_jobs: 2, skipped_jobs: 0, first_attempt_requests: 2, max_possible_requests: 4 }), { status: 200 }))
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }))
    }))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('评分范围'), { target: { value: 'all_scored' } })
    expect(await screen.findByText('4')).toBeTruthy()
    await act(async () => {
      resolveFirst(new Response(JSON.stringify({ eligible_jobs: 500, skipped_jobs: 0, first_attempt_requests: 500, max_possible_requests: 1000 }), { status: 200 }))
    })
    expect(screen.queryByText('1000')).toBeNull()
    expect(screen.getByText('4')).toBeTruthy()
  })

  it('does not start an overlapping poll while the previous run response is slow', async () => {
    vi.useFakeTimers()
    let resolveFirst!: (value: Response) => void
    let resolveSecond!: (value: Response) => void
    let runCalls = 0
    const runResponse = (completed: number) => new Response(JSON.stringify([
      { id: 'run-1', status: 'running', remaining_job_ids: ['a', 'b'], progress: { ai_total: 4, ai_completed: completed } },
    ]), { status: 200, headers: { 'Content-Type': 'application/json' } })
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      if (String(input) === '/api/scoring/runs') {
        runCalls += 1
        return new Promise<Response>(resolve => {
          if (runCalls === 1) resolveFirst = resolve
          else resolveSecond = resolve
        })
      }
      return Promise.resolve(new Response(JSON.stringify({ eligible_jobs: 0 }), { status: 200 }))
    })
    vi.stubGlobal('fetch', fetchMock)
    const props = { selectedJobIds: [], onClose: vi.fn(), onStart: vi.fn() }
    render(<ScoreJobsDialog open {...props} />)

    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(runCalls).toBe(1)
    await act(async () => { resolveFirst(runResponse(1)) })
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('25')

    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(runCalls).toBe(2)
    await act(async () => { resolveSecond(runResponse(2)) })
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('50')
  })

  it('shows a timeout error instead of swallowing aborted timeout polls', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/scoring/runs') {
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
        })
      }
      return Promise.resolve(new Response(JSON.stringify({ eligible_jobs: 0 }), { status: 200 }))
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
    expect(screen.getByText('刷新评分进度超时，请检查服务连接。')).toBeTruthy()
  })

  it('forces a fresh runs fetch after runAction even when a poll is in flight', async () => {
    let runCalls = 0
    let status = 'running'
    let resolveFirstPoll!: (value: Response) => void
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const url = String(input)
      if (url === '/api/scoring/runs') {
        runCalls += 1
        if (runCalls === 2) {
          return new Promise<Response>(resolve => { resolveFirstPoll = resolve })
        }
        return Promise.resolve(new Response(JSON.stringify([{ id: 'run-1', status, remaining_job_ids: ['a'], progress: {} }]), { status: 200 }))
      }
      if (url.endsWith('/pause')) {
        status = 'paused'
        return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }))
      }
      return Promise.resolve(new Response(JSON.stringify({ eligible_jobs: 0 }), { status: 200 }))
    }))
    vi.useFakeTimers()
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(runCalls).toBe(2)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '暂停' })) })
    expect(runCalls).toBe(3)
    await act(async () => { resolveFirstPoll(new Response(JSON.stringify([{ id: 'run-1', status: 'running', remaining_job_ids: ['a'], progress: {} }]), { status: 200 })) })
    expect(screen.getByText('已暂停 · 剩余 1 个岗位')).toBeTruthy()
  })

})


describe('ScoreJobsDialog cooperative end', () => {
  it('disables pause and resume buttons while an action is in flight', async () => {
    let actionCalls = 0
    let resolveAction!: (value: Response) => void
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/resume')) {
        actionCalls += 1
        return new Promise<Response>(resolve => { resolveAction = resolve })
      }
      return Promise.resolve(new Response(JSON.stringify(
        url === '/api/scoring/runs'
          ? [{ id: 'run-1', status: 'paused', recoverable: true, remaining_job_ids: ['a'], progress: {} }]
          : { eligible_jobs: 0 }
      ), { status: 200 }))
    }))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    const resumeBtn = await screen.findByRole('button', { name: '继续' }) as HTMLButtonElement
    fireEvent.click(resumeBtn)
    expect(resumeBtn.disabled).toBe(true)
    fireEvent.click(resumeBtn)
    expect(actionCalls).toBe(1)
    await act(async () => { resolveAction(new Response(JSON.stringify({ ok: true }), { status: 200 })) })
  })

  it('keeps an ending run visible and blocks another start until it exits', async () => {
    let status = 'running'
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/end')) status = 'stopping'
      const run = { id: 'run-1', status, remaining_job_ids: ['a'], progress: {} }
      return new Response(JSON.stringify(
        url === '/api/scoring/runs' ? [run] : url.endsWith('/end') ? run : { eligible_jobs: 1 }
      ), { status: url.endsWith('/end') ? 202 : 200 })
    }))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: '结束' }))
    expect(await screen.findByText('正在结束 · 剩余 1 个岗位')).toBeTruthy()
    expect(await screen.findByText('已请求结束，正在等待评分处理退出。')).toBeTruthy()
    expect((screen.getByRole('button', { name: '结束' }) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByRole('button', { name: '确认开始评分' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('treats pending runs as active and blocks starting another run', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input) === '/api/scoring/runs'
        ? [{ id: 'run-p', status: 'pending', remaining_job_ids: ['a', 'b'], progress: {} }]
        : { eligible_jobs: 2 }
    ), { status: 200 })))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    expect(await screen.findByText('准备中 · 剩余 2 个岗位')).toBeTruthy()
    expect((screen.getByRole('button', { name: '确认开始评分' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows an error instead of crashing when /api/scoring/runs returns a non-array', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input) === '/api/scoring/runs' ? { unexpected: true } : { eligible_jobs: 0 }
    ), { status: 200 })))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={vi.fn()} onStart={vi.fn()} />)
    expect(await screen.findByText('无法刷新评分进度，请检查服务连接。')).toBeTruthy()
  })

  it('exposes dialog semantics and closes on Escape when idle', async () => {
    const onClose = vi.fn()
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input) === '/api/scoring/runs' ? [] : { eligible_jobs: 0 }
    ), { status: 200 })))
    render(<ScoreJobsDialog open selectedJobIds={[]} onClose={onClose} onStart={vi.fn()} />)
    await screen.findByRole('dialog')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
