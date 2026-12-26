import { useEffect, useState } from 'react'
import { X } from 'lucide-react'

interface ScoreComponent {
  score: number
  max_score: number
  evidence: string
}

interface ScoreTrace {
  schema_version?: number
  role_summary?: string
  components?: Record<string, ScoreComponent>
  raw_score?: number
  final_score?: number
  caps?: string[]
  hard_gaps?: string[]
  summary_reason?: string
  missing?: string
  review_status?: string
}

interface ScoreTraceResponse {
  job_id?: string
  state?: string
  trace?: ScoreTrace
  error?: string
}

interface ScoreTraceDrawerProps {
  jobId: string | null
  company?: string
  title?: string
  onClose: () => void
}

const COMPONENT_LABELS: Record<string, string> = {
  core_duties: '核心职责',
  transferable_evidence: '可迁移经历',
  hard_requirements: '硬性要求',
  tools_industry: '工具与行业',
  practical_fit: '实操匹配',
}

const CAP_LABELS: Record<string, string> = {
  technical_required: '技术硬性要求封顶',
  sales_acquisition_core: '销售拓客核心封顶',
  weak_core_transfer: '核心经历迁移偏弱封顶',
}

const STATE_LABELS: Record<string, string> = {
  legacy_missing: '该岗位是历史评分，没有留存结构化评分依据。',
  prefilter_only: '该岗位在预筛阶段停止，未生成 AI 评分依据。',
  failed: 'AI 评分失败，未生成评分依据。',
  unavailable: '暂无可用的评分依据。',
}

export function ScoreTraceDrawer({ jobId, company, title, onClose }: ScoreTraceDrawerProps) {
  const [loading, setLoading] = useState(false)
  const [data, setData] = useState<ScoreTraceResponse | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!jobId) {
      setData(null)
      setError('')
      return
    }
    const controller = new AbortController()
    setLoading(true)
    setData(null)
    setError('')
    fetch(`/api/jobs/${encodeURIComponent(jobId)}/score-trace`, { signal: controller.signal })
      .then(async response => {
        const payload = await response.json().catch(() => ({})) as ScoreTraceResponse
        if (!response.ok) throw new Error(payload.error === 'job_not_found' ? '岗位不存在' : '读取评分依据失败')
        return payload
      })
      .then(payload => setData(payload))
      .catch(err => {
        if (err?.name !== 'AbortError') setError(err instanceof Error ? err.message : '读取评分依据失败')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [jobId])

  useEffect(() => {
    if (!jobId) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [jobId, onClose])

  if (!jobId) return null

  const trace = data?.state === 'available' ? data.trace : undefined
  const components = trace?.components ? Object.entries(trace.components) : []

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="评分依据">
      <button
        type="button"
        aria-label="关闭评分依据"
        onClick={onClose}
        className="flex-1 bg-black/30"
      />
      <aside className="flex h-full w-full max-w-lg flex-col overflow-y-auto border-l border-card-border bg-card shadow-sm">
        <div className="flex items-start justify-between gap-4 border-b border-card-border px-6 py-5">
          <div>
            <p className="text-xs font-bold text-muted">评分依据</p>
            <h2 className="mt-1 text-base font-black text-foreground">{company || '岗位'}</h2>
            {title && <p className="text-xs text-muted">{title}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="rounded-lg p-1 text-muted transition hover:bg-surface hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 px-6 py-5 text-sm">
          {loading && <p className="text-muted">正在读取评分依据…</p>}
          {error && <p role="alert" className="text-sm font-bold text-danger">{error}</p>}
          {!loading && !error && data && !trace && (
            <p className="leading-6 text-muted">{STATE_LABELS[data.state || ''] || '暂无可用的评分依据。'}</p>
          )}

          {!loading && !error && trace && (
            <>
              {trace.summary_reason && (
                <div className="rounded-xl border border-card-border bg-surface p-4">
                  <p className="text-xs font-black text-primary">结论</p>
                  <p className="mt-1 leading-6 text-foreground">{trace.summary_reason}</p>
                </div>
              )}

              {(trace.raw_score !== undefined || trace.final_score !== undefined) && (
                <div className="flex items-center gap-3 text-xs font-bold">
                  <span className="rounded-full border border-card-border bg-surface px-3 py-1 text-muted">
                    原始分 {trace.raw_score ?? '—'}
                  </span>
                  <span className="rounded-full border border-card-border bg-surface px-3 py-1 text-foreground">
                    最终分 {trace.final_score ?? '—'}
                  </span>
                  {trace.review_status && (
                    <span className="text-muted">{trace.review_status === 'reviewed' ? '已复核' : '初评'}</span>
                  )}
                </div>
              )}

              {trace.role_summary && (
                <div>
                  <p className="mb-1 text-xs font-black text-primary">岗位职责概述</p>
                  <p className="leading-6 text-muted">{trace.role_summary}</p>
                </div>
              )}

              {components.length > 0 && (
                <div className="space-y-3">
                  <p className="text-xs font-black text-primary">分项得分</p>
                  {components.map(([key, item]) => (
                    <div key={key} className="rounded-xl border border-card-border p-4">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-foreground">{COMPONENT_LABELS[key] || key}</span>
                        <span className="text-xs font-bold text-muted">
                          {item.score} / {item.max_score}
                        </span>
                      </div>
                      {item.evidence && <p className="mt-2 leading-6 text-muted">{item.evidence}</p>}
                    </div>
                  ))}
                </div>
              )}

              {Boolean(trace.caps?.length) && (
                <div>
                  <p className="mb-2 text-xs font-black text-primary">封顶原因</p>
                  <ul className="list-disc space-y-1 pl-5 text-muted">
                    {trace.caps?.map(cap => <li key={cap}>{CAP_LABELS[cap] || cap}</li>)}
                  </ul>
                </div>
              )}

              {Boolean(trace.hard_gaps?.length) && (
                <div>
                  <p className="mb-2 text-xs font-black text-primary">硬性缺口</p>
                  <ul className="list-disc space-y-1 pl-5 text-muted">
                    {trace.hard_gaps?.map(gap => <li key={gap}>{gap}</li>)}
                  </ul>
                </div>
              )}

              {trace.missing && (
                <p className="text-xs text-muted">缺失信息：{trace.missing}</p>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  )
}
