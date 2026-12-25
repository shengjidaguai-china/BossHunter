import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'

const fields = [
  ['reasoning_effort', '全局思考强度', 'default'],
  ['scoring_reasoning_effort', '岗位评分强度', 'inherit'],
  ['greeting_reasoning_effort', '招呼语生成强度', 'inherit'],
  ['greeting_review_reasoning_effort', '招呼语质量检查强度', 'inherit'],
] as const

type Update = (path: string, value: string) => void

export function resetReasoningSettings(update: Update) {
  for (const [key, , initial] of fields) update('ai.' + key, initial)
}

const tasks = { scoring: '岗位评分', greeting: '招呼语生成', greeting_review: '质量检查', other: '其他任务' }
type Snapshot = {
  task: keyof typeof tasks
  model: string
  mode: string
  requested: string | null
  parameter: string | null
  value: string | null
  fallback: boolean
  status: string
}

function describe(row: Snapshot) {
  if (row.status === 'unsupported') return '设置不兼容，未发送'
  if (row.status === 'unsupported_effort') return '接口拒绝该设置'
  if (row.status !== 'unconfirmed') return '请求失败'
  return row.value ? '服务端未确认实际强度' : '未指定强度'
}

export function ReasoningSettings({ ai, update }: { ai: Record<string, string>, update: Update }) {
  const [records, setRecords] = useState<Snapshot[]>()
  const [loading, setLoading] = useState(false)
  const [failed, setFailed] = useState(false)
  const incompatible = ['off', 'disabled'].includes(ai.thinking)
  const specified = fields.some(([key]) => ai[key] && !['inherit', 'default'].includes(ai[key]))

  async function refresh() {
    setLoading(true)
    setFailed(false)
    try {
      const response = await fetch('/api/diagnostics/reasoning', { cache: 'no-store' })
      const data = await response.json()
      if (!response.ok || !Array.isArray(data.requests)) throw new Error()
      setRecords(data.requests)
    } catch {
      setFailed(true)
    } finally {
      setLoading(false)
    }
  }

  return (
    <section aria-label="思考强度" className="space-y-3 rounded-xl border border-card-border bg-surface p-4">
      <div className="grid gap-3 md:grid-cols-2">
        {fields.map(([key, label, initial]) => (
          <label key={key} className="space-y-1 text-xs font-bold text-foreground">
            <span>{label}</span>
            <Select aria-label={label} className="appearance-auto font-normal" value={ai[key] || initial}
              onChange={e => update('ai.' + key, e.target.value)}>
              {initial === 'inherit' && <option value="inherit">跟随全局</option>}
              <option value="default">不指定</option>
              <option value="low">低（low）</option>
              <option value="medium">中（medium）</option>
              <option value="high">高（high）</option>
              <option value="max">最高（max）</option>
            </Select>
          </label>
        ))}
      </div>
      {incompatible && specified && <p role="alert" className="text-xs text-danger">请将 Thinking 模式改为自动兼容或强制开启，或取消指定强度。</p>}
      <p className="text-xs leading-5 text-muted">
        选择“不指定”可单独取消全局强度。指定强度后，自动兼容和强制开启都会优先使用强度，跳过 Thinking 预算，仍受任务输出上限约束。接口拒绝时会报错，不自动降级。
      </p>
      <p className="text-xs leading-5 text-muted">
        {ai.provider === 'anthropic'
          ? 'Claude Opus / Sonnet 4.6 使用自适应思考和 output_config.effort。其他 Anthropic 模型请选不指定。'
          : 'GPT-5.2 的 max 会发送 xhigh。DeepSeek V4 支持 max，medium 会发送 high。其他兼容模型请按接口支持情况选择 low、medium 或 high。'}
      </p>
      <Button type="button" size="sm" variant="secondary" disabled={loading} onClick={refresh}>
        {loading ? '读取中…' : '查看最近推理请求'}
      </Button>
      <div aria-live="polite" className="space-y-2 text-xs leading-5 text-muted">
        {failed ? <p className="text-danger">读取失败，请检查工作台后端是否已更新并启动。</p> : records && <>
          <p>{records.length ? '仅显示本次工作台运行期间每类任务的最近一次请求。' : '本次工作台启动后还没有推理请求。'}</p>
          {records.map(row => <div key={row.task} className="break-words border-t border-card-border pt-2">
            <p className="font-semibold text-foreground">{tasks[row.task]} · {row.model} · {row.mode}</p>
            <p>选择 {row.requested || '不指定'} · {row.parameter ? row.parameter + '=' + row.value : '未发送强度参数'}
              {' · '}{row.fallback ? '已兼容回退' : '未回退'} · {describe(row)}</p>
          </div>)}
        </>}
      </div>
    </section>
  )
}
