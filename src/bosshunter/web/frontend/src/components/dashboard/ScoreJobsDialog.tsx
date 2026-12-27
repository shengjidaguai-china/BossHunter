import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ScoringProgress } from './ScoringProgress'
import { Button } from '@/components/ui/button'

type ScoreScope = 'pending' | 'failed' | 'selected' | 'all_scored'

interface ScorePreview {
  eligible_jobs: number
  skipped_jobs: number
  first_attempt_requests: number
  max_attempts_per_job: number
  max_possible_requests: number
  note: string
}

interface ScoreJobsDialogProps {
  open: boolean
  selectedJobIds: string[]
  onClose: () => void
  /** 返回启动结果：成功返回 ok:true（弹窗自动关闭），失败返回错误信息（弹窗保留并展示）。 */
  onStart: (options: { scope: ScoreScope; limit: number | null; job_ids: string[]; force_rescore: boolean }) => Promise<{ ok: boolean; error?: string }>
}

interface ScoringRun {
  id: string
  status: string
  remaining_job_ids: string[]
  progress?: Record<string, number>
  pause_reason?: string
  recoverable?: boolean
}

const scopeLabels: Record<ScoreScope, string> = {
  pending: '未评分 / 失败',
  failed: '只重试失败',
  selected: '岗位池已选',
  all_scored: '重新评分全部有效评分岗位',
}

export function ScoreJobsDialog({ open, selectedJobIds, onClose, onStart }: ScoreJobsDialogProps) {
  const [scope, setScope] = useState<ScoreScope>('pending')
  const [limitText, setLimitText] = useState('全部')
  const [preview, setPreview] = useState<ScorePreview | null>(null)
  const [runs, setRuns] = useState<ScoringRun[]>([])
  const [runsError, setRunsError] = useState('')
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const runsRequestRef = useRef<AbortController | null>(null)
  const runsRequestRevisionRef = useRef(0)
  const previewRequestRef = useRef<AbortController | null>(null)
  const previewRevisionRef = useRef(0)

  const normalizedLimit = limitText.trim()
  const limitValid = normalizedLimit === ''
    || normalizedLimit === '全部'
    || normalizedLimit.toLowerCase() === 'all'
    || (/^\d+$/.test(normalizedLimit) && Number(normalizedLimit) >= 1 && Number(normalizedLimit) <= 10000)
  const limit = useMemo(() => {
    if (normalizedLimit === '' || normalizedLimit === '全部' || normalizedLimit.toLowerCase() === 'all') return null
    return Number(normalizedLimit)
  }, [limitText])

  const loadPreview = async () => {
    previewRequestRef.current?.abort()
    const revision = ++previewRevisionRef.current
    if (!limitValid) {
      previewRequestRef.current = null
      setPreview(null)
      setLoading(false)
      setMessage('评分数量请输入 1 到 10000 的整数，或输入“全部”。')
      return
    }
    const controller = new AbortController()
    previewRequestRef.current = controller
    setLoading(true)
    setMessage('')
    try {
      const forceRescore = scope === 'all_scored'
      const jobIds = scope === 'selected' ? selectedJobIds : []
      const res = await fetch('/api/scoring/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({ options: { scope, limit, job_ids: jobIds, force_rescore: forceRescore } }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.error || '无法生成评分预览')
      if (!controller.signal.aborted && revision === previewRevisionRef.current) setPreview(data)
    } catch (err) {
      if (!controller.signal.aborted && revision === previewRevisionRef.current) {
        setPreview(null)
        setMessage(err instanceof Error ? err.message : '无法生成评分预览')
      }
    } finally {
      if (previewRequestRef.current === controller) previewRequestRef.current = null
      if (revision === previewRevisionRef.current) setLoading(false)
    }
  }

  const loadRuns = useCallback(async (force = false) => {
    // A slow response must not overlap the next poll and overwrite a newer progress value.
    if (runsRequestRef.current) {
      if (!force) return
      runsRequestRevisionRef.current += 1
      runsRequestRef.current.abort()
      runsRequestRef.current = null
    }
    const controller = new AbortController()
    const revision = ++runsRequestRevisionRef.current
    runsRequestRef.current = controller
    let timedOut = false
    const timeout = window.setTimeout(() => { timedOut = true; controller.abort() }, 15000)
    try {
      const res = await fetch('/api/scoring/runs', { cache: 'no-store', signal: controller.signal })
      if (!res.ok) throw new Error('无法刷新评分进度，请检查服务连接。')
      const data: unknown = await res.json()
      if (!Array.isArray(data)) throw new Error('无法刷新评分进度，请检查服务连接。')
      if (!controller.signal.aborted && runsRequestRef.current === controller && revision === runsRequestRevisionRef.current) {
        setRuns(data as ScoringRun[])
        setRunsError('')
      }
    } catch {
      if ((timedOut || !controller.signal.aborted) && runsRequestRef.current === controller && revision === runsRequestRevisionRef.current) {
        setRunsError(timedOut ? '刷新评分进度超时，请检查服务连接。' : '无法刷新评分进度，请检查服务连接。')
      }
    } finally {
      window.clearTimeout(timeout)
      if (runsRequestRef.current === controller) runsRequestRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!open) return
    void loadRuns()
    const timer = window.setInterval(() => void loadRuns(), 3000)
    return () => {
      window.clearInterval(timer)
      runsRequestRevisionRef.current += 1
      runsRequestRef.current?.abort()
      runsRequestRef.current = null
    }
  }, [open, loadRuns])

  useEffect(() => {
    if (!open) return
    void loadPreview()
    return () => {
      previewRevisionRef.current += 1
      previewRequestRef.current?.abort()
      previewRequestRef.current = null
    }
  }, [open, scope, limit, selectedJobIds.join(',')])

  useEffect(() => {
    if (!open || loading) return
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) onClose()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [open, loading, onClose])

  if (!open) return null

  const start = async () => {
    if (!preview?.eligible_jobs) return
    if (scope === 'all_scored' && !window.confirm('将重新评分所有仍可重评的有效评分岗位，已进入投递链路的岗位不会触碰。确认继续？')) return
    if (!window.confirm(`本轮最多发出 ${preview.max_possible_requests} 次 AI 请求，是否开始？`)) return
    setLoading(true)
    setMessage('')
    try {
      const result = await onStart({ scope, limit, job_ids: scope === 'selected' ? selectedJobIds : [], force_rescore: scope === 'all_scored' })
      if (result.ok) {
        onClose()
        return
      }
      setMessage(result.error || '启动评分失败，请稍后重试。')
    } catch (err) {
      setMessage(err instanceof Error ? err.message : '启动评分失败，请稍后重试。')
    } finally {
      setLoading(false)
    }
  }

  const runAction = async (run: ScoringRun, action: 'pause' | 'resume' | 'end') => {
    if (loading) return
    setLoading(true)
    setMessage('')
    try {
      const res = await fetch(`/api/scoring/runs/${run.id}/${action}`, { method: 'POST' })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.error || '评分任务操作失败')
      await loadRuns(true)
      await loadPreview()
      setMessage(action === 'resume' ? '已从剩余岗位继续评分。' : action === 'pause' ? '已请求暂停，当前完成结果会保留。' : res.status === 202 ? '已请求结束，正在等待评分处理退出。' : '已结束评分任务。')
    } catch (err) {
      setMessage(err instanceof Error ? err.message : '评分任务操作失败')
    } finally {
      setLoading(false)
    }
  }

  const activeRun = runs.find(run => ['pending', 'running', 'stopping', 'paused'].includes(run.status))

  return (
    <div role="dialog" aria-modal="true" aria-labelledby="score-jobs-dialog-title" className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-5">
      <div className="w-full max-w-xl rounded-3xl border border-card-border bg-card p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="text-xs font-black tracking-[0.18em] text-primary">AI SCORING</div>
            <h3 id="score-jobs-dialog-title" className="mt-1 text-2xl font-black">单独 AI 评分</h3>
            <p className="mt-1 text-sm leading-6 text-muted">复用当前岗位池，不重新采集岗位；进入投递链路的岗位不会重评。</p>
          </div>
          <Button variant="secondary" size="sm" onClick={onClose}>关闭</Button>
        </div>
        <div className="mt-5 space-y-4">
          <label className="block text-xs font-bold text-muted">
            评分范围
            <select value={scope} onChange={event => setScope(event.target.value as ScoreScope)} className="mt-1 w-full rounded-xl border border-card-border bg-surface px-3 py-2 text-sm text-foreground outline-none focus:border-primary">
              {Object.entries(scopeLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
            </select>
          </label>
          <label className="block text-xs font-bold text-muted">
            数量（输入正整数，或输入“全部”）
            <input value={limitText} onChange={event => setLimitText(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-surface px-3 py-2 text-sm text-foreground outline-none focus:border-primary" />
          </label>
          {scope === 'selected' && <div className="rounded-xl bg-secondary px-3 py-2 text-sm text-primary">岗位池已选择 {selectedJobIds.length} 条</div>}
          {preview && (
            <div className="grid grid-cols-2 gap-2 text-sm">
              <Metric label="符合条件" value={preview.eligible_jobs} />
              <Metric label="将跳过" value={preview.skipped_jobs} />
              <Metric label="首轮最多请求" value={preview.first_attempt_requests} />
              <Metric label="考虑重试最大请求" value={preview.max_possible_requests} />
            </div>
          )}
          <div className="rounded-2xl border border-warning-border bg-warning-soft p-3 text-xs leading-5 text-warning-strong">
            基础预览不会调用 AI。正式评分会产生模型请求；单岗位格式错误会记录并继续，鉴权、额度、模型或连续网络错误会安全暂停。
          </div>
          {runs.filter(run => ['pending', 'running', 'stopping', 'paused'].includes(run.status)).slice(0, 3).map(run => (
            <div key={run.id} className="rounded-2xl border border-card-border bg-surface p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-black">{run.status === 'pending' ? '准备中' : run.status === 'running' ? '评分中' : run.status === 'stopping' ? '正在结束' : '已暂停'} · 剩余 {run.remaining_job_ids.length} 个岗位</span><div className="flex gap-2">{run.status === 'running' && <Button variant="secondary" size="sm" disabled={loading} onClick={() => void runAction(run, 'pause')}>暂停</Button>}{run.recoverable && <Button size="sm" disabled={loading} onClick={() => void runAction(run, 'resume')}>继续</Button>}<Button variant="ghost" size="sm" disabled={loading || run.status === 'stopping'} onClick={() => void runAction(run, 'end')}>结束</Button></div></div>
              <ScoringProgress metrics={run.progress} status={run.status} />
              {run.pause_reason && <p className="mt-1 text-xs text-muted">{run.pause_reason}</p>}
            </div>
          ))}
          {runsError && <p className="text-sm text-danger" role="status">{runsError}</p>}
          {message && <div className="rounded-xl bg-secondary px-3 py-2 text-sm text-primary">{message}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose}>取消</Button>
            <Button onClick={start} disabled={loading || !limitValid || !preview?.eligible_jobs || Boolean(activeRun)}>{loading ? '处理中...' : '确认开始评分'}</Button>
          </div>
        </div>
      </div>
    </div>
  )
}

function Metric({ label, value }: { label: string; value: number }) {
  return <div className="rounded-xl border border-card-border bg-surface p-3"><div className="text-xs text-muted">{label}</div><div className="mt-1 text-xl font-black text-primary">{value}</div></div>
}
