import { useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, RefreshCw, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import type { WorkbenchTask } from '@/hooks/useDashboard'
import { PLATFORM_IDS, PLATFORM_LABELS, PLATFORM_SHORT_LABELS, isPlatformId, type PlatformId } from '@/lib/platforms'


interface PlatformDraft {
  enabled: boolean
  keywords: string
  cities: string
  cityCodes: string
  maxPages: string
  sort: string
}

interface PlatformCityOption {
  name: string
  code: string
}

interface ResumableRun {
  id: string
  created_at: string
  can_resume: boolean
  options: {
    auto_score: boolean
    platforms: { boss: { keywords: string[]; cities: string[]; max_pages: number } }
  }
}

interface CollectJobsDialogProps {
  open: boolean
  mode?: 'collect' | 'full'
  activeTask: WorkbenchTask | null
  onClose: () => void
  /** 返回启动结果：成功返回 ok:true（弹窗自动关闭），失败返回错误信息（弹窗保留并展示）。 */
  onStart: (options: Record<string, unknown>) => Promise<{ ok: boolean; error?: string }>
}

const initialDrafts: Record<PlatformId, PlatformDraft> = {
  boss: { enabled: true, keywords: '', cities: '', cityCodes: '', maxPages: '3', sort: 'default' },
  zhilian: { enabled: false, keywords: '', cities: '', cityCodes: '', maxPages: '1', sort: 'default' },
  '51job': { enabled: false, keywords: '', cities: '上海', cityCodes: '上海=020000', maxPages: '1', sort: 'default' },
  liepin: { enabled: false, keywords: '', cities: '', cityCodes: '', maxPages: '1', sort: 'default' },
  shixiseng: { enabled: false, keywords: '', cities: '', cityCodes: '', maxPages: '1', sort: 'default' },
}

function splitValues(value: string) {
  return value.split(/[,，\n]/).map(item => item.trim()).filter(Boolean)
}

function parseCityCodes(value: string) {
  const result: Record<string, string> = {}
  value.split(/[,，\n]/).forEach(item => {
    const [city, code] = item.split(/[=:：]/).map(part => part.trim())
    if (city && code) result[city] = code
  })
  return result
}

function normalizeCityName(value: string) {
  const city = value.trim()
  return city.replace(/市$/, '')
}

function findPlatformCity(city: string, options: PlatformCityOption[]) {
  const target = normalizeCityName(city)
  return options.find(option => normalizeCityName(option.name) === target)
}

function draftFromConfig(config: Record<string, any> | null, platform: PlatformId): PlatformDraft {
  const legacy = platform === 'boss' && config?.search && typeof config.search === 'object' ? config.search : {}
  const specific = config?.platforms?.[platform]?.search && typeof config.platforms[platform].search === 'object'
    ? config.platforms[platform].search
    : {}
  const configured = {
    ...legacy,
    ...specific,
    keywords: specific.keywords?.length ? specific.keywords : legacy.keywords,
    cities: specific.cities?.length ? specific.cities : legacy.cities,
    city_codes: Object.keys(specific.city_codes || {}).length ? specific.city_codes : legacy.city_codes,
    max_pages: specific.max_pages || legacy.max_pages,
    sort: specific.sort || legacy.sort,
  }
  const cities = Array.isArray(configured.cities) && configured.cities.length
    ? configured.cities
    : platform === 'boss' ? (config?.profile?.target_cities || []) : []
  return {
    enabled: config?.platforms?.[platform]?.enabled ?? platform === 'boss',
    keywords: Array.isArray(configured.keywords) ? configured.keywords.join(', ') : '',
    cities: cities.join(', '),
    cityCodes: configured.city_codes && typeof configured.city_codes === 'object'
      ? Object.entries(configured.city_codes).map(([city, code]) => `${city}=${code}`).join(', ')
      : '',
    maxPages: String(configured.max_pages || (platform === 'boss' ? 3 : 1)),
    sort: configured.sort || (platform === 'boss' ? 'default' : 'default'),
  }
}

export function CollectJobsDialog({ open, mode = 'collect', activeTask, onClose, onStart }: CollectJobsDialogProps) {
  const [drafts, setDrafts] = useState(initialDrafts)
  const [order, setOrder] = useState<PlatformId[]>(['boss'])
  const [autoScore, setAutoScore] = useState(false)
  const [cityPolicy, setCityPolicy] = useState({ enabled: true, warmup_minutes: 10, window_minutes: 5, min_new_jobs: 5 })
  const [continuous, setContinuous] = useState(false)
  const [durationHours, setDurationHours] = useState(8)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const [resumableRuns, setResumableRuns] = useState<ResumableRun[]>([])
  const [resumeRunId, setResumeRunId] = useState('')
  const [zhilianCities, setZhilianCities] = useState<PlatformCityOption[]>([])
  const [job51Cities, setJob51Cities] = useState<PlatformCityOption[]>([])
  const [liepinCities, setLiepinCities] = useState<PlatformCityOption[]>([])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setResumableRuns([])
    setResumeRunId('')
    setContinuous(false)
    if (mode === 'collect') {
      fetch('/api/collection/runs?limit=100', { cache: 'no-store' })
        .then(response => {
          if (!response.ok) throw new Error('读取未完成任务失败')
          return response.json()
        })
        .then((runs: ResumableRun[]) => {
          if (cancelled) return
          const available = runs.filter(run => run.can_resume)
          setResumableRuns(available)
          setResumeRunId(available[0]?.id || '')
        })
        .catch(() => {
          if (!cancelled) setError('读取未完成任务失败，可关闭窗口后重试。')
        })
    }
    fetch('/api/config', { cache: 'no-store' })
      .then(response => response.json())
      .then(config => {
        if (cancelled) return
        const nextBoss = draftFromConfig(config, 'boss')
        const nextZhilian = draftFromConfig(config, 'zhilian')
        const nextJob51 = draftFromConfig(config, '51job')
        const nextLiepin = draftFromConfig(config, 'liepin')
        const nextShixiseng = draftFromConfig(config, 'shixiseng')
        if (mode === 'full') {
          nextZhilian.enabled = false
          nextJob51.enabled = false
          nextLiepin.enabled = false
          nextShixiseng.enabled = false
        }
        const configuredOrder = Array.isArray(config?.collection?.default_order) ? config.collection.default_order : ['boss']
        const enabledFromConfig = PLATFORM_IDS.filter(platform => config?.platforms?.[platform]?.enabled === true)
        const nextOrder = [...configuredOrder, ...enabledFromConfig].filter((item: unknown, index, values): item is PlatformId =>
          (isPlatformId(item)) && values.indexOf(item) === index,
        )
        setDrafts({ boss: nextBoss, zhilian: nextZhilian, '51job': nextJob51, liepin: nextLiepin, shixiseng: nextShixiseng })
        setOrder(mode === 'full' ? ['boss'] : (nextOrder.length ? nextOrder : ['boss']))
        setAutoScore(mode === 'full' || config?.collection?.auto_score_default === true)
        setCityPolicy({ enabled: true, warmup_minutes: 10, window_minutes: 5, min_new_jobs: 5, ...(config?.platforms?.boss?.search?.city_yield_policy || config?.search?.city_yield_policy || {}) })
      })
      .catch(() => {
        if (!cancelled) setError('读取采集默认配置失败，可直接填写后启动。')
      })
    fetch('/api/cities?platform=zhilian', { cache: 'no-store' })
      .then(response => response.json())
      .then(data => {
        if (cancelled) return
        if (Array.isArray(data.cities)) setZhilianCities(data.cities)
        if (!data.ok && !cancelled) setError(data.error || '读取内置智联城市目录失败。')
      })
      .catch(() => {
        if (!cancelled) setError('读取内置智联城市目录失败，可稍后重试。')
      })
    fetch('/api/cities?platform=51job', { cache: 'no-store' })
      .then(response => response.json())
      .then(data => {
        if (cancelled) return
        if (Array.isArray(data.cities)) setJob51Cities(data.cities)
        if (!data.ok) setError(data.error || '读取 51job 城市目录失败。')
      })
      .catch(() => {
        if (!cancelled) setError('读取 51job 城市目录失败，可稍后重试。')
      })
    fetch('/api/cities?platform=liepin', { cache: 'no-store' })
      .then(response => response.json())
      .then(data => {
        if (cancelled) return
        if (Array.isArray(data.cities)) setLiepinCities(data.cities)
        if (!data.ok) setError(data.error || '读取猎聘城市目录失败。')
      })
      .catch(() => {
        if (!cancelled) setError('读取猎聘城市目录失败，可稍后重试。')
      })
    return () => { cancelled = true }
  }, [open, mode])

  const enabledOrder = useMemo(
    () => order.filter(platform => drafts[platform].enabled),
    [drafts, order],
  )

  if (!open) return null

  const updateDraft = (platform: PlatformId, key: keyof PlatformDraft, value: string | boolean) => {
    setDrafts(previous => ({ ...previous, [platform]: { ...previous[platform], [key]: value } }))
    setError('')
  }

  const togglePlatform = (platform: PlatformId, enabled: boolean) => {
    updateDraft(platform, 'enabled', enabled)
    setOrder(previous => enabled
      ? [...previous.filter(item => item !== platform), platform]
      : previous.filter(item => item !== platform))
  }

  const move = (platform: PlatformId, direction: -1 | 1) => {
    setOrder(previous => {
      const index = previous.indexOf(platform)
      const target = index + direction
      if (index < 0 || target < 0 || target >= previous.length) return previous
      const next = [...previous]
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })
  }

  const start = () => {
    if (starting) return
    if (!enabledOrder.length) {
      setError('至少勾选一个平台。')
      return
    }
    const platforms: Record<string, unknown> = {}
    for (const platform of enabledOrder) {
      const draft = drafts[platform]
      const keywords = splitValues(draft.keywords)
      const cities = splitValues(draft.cities)
      if (!keywords.length || !cities.length) {
        setError(`${PLATFORM_LABELS[platform]} 需要至少一个关键词和城市。`)
        return
      }
      const configuredCodes = parseCityCodes(draft.cityCodes)
      const platformCities = platform === 'zhilian' ? zhilianCities : platform === '51job' ? job51Cities : platform === 'liepin' ? liepinCities : []
      const cityCodes = platform !== 'boss'
        ? Object.fromEntries(cities.map(city => [city, findPlatformCity(city, platformCities)?.code || configuredCodes[city] || '']).filter(([, code]) => code))
        : configuredCodes
      if (platform !== 'boss' && platform !== 'shixiseng' && cities.some(city => !cityCodes[city])) {
        const missing = cities.filter(city => !cityCodes[city]).join('、')
        setError(`${PLATFORM_SHORT_LABELS[platform]} 内置城市目录暂未收录：${missing}。请选择已验证城市。`)
        return
      }
      platforms[platform] = {
        keywords,
        cities,
        city_codes: cityCodes,
        max_pages: Number(draft.maxPages),
        sort: draft.sort,
        ...(platform === 'boss' ? { city_yield_policy: cityPolicy } : {}),
      }
    }
    if (continuous && (mode !== 'collect' || enabledOrder.join(',') !== 'boss')) {
      setError('持续采集只支持单独 BOSS 采集。')
      return
    }
    void submit({ platform_order: enabledOrder, auto_score: mode === 'full' ? true : autoScore, platforms,
      ...(continuous ? { continuous_collection: { enabled: true, max_duration_hours: durationHours } } : {}) })
  }

  const submit = async (options: Record<string, unknown>) => {
    if (starting) return
    setStarting(true)
    setError('')
    try {
      const result = await onStart(options)
      if (result.ok) {
        onClose()
        return
      }
      setError(result.error || '启动失败，请稍后重试。')
    } catch (err) {
      setError(err instanceof Error ? err.message : '启动失败，请稍后重试。')
    } finally {
      setStarting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4" role="dialog" aria-modal="true" aria-label="岗位采集">
      <div className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-3xl border border-card-border bg-card p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="text-xs font-black tracking-[0.18em] text-primary">COLLECT JOBS</div>
            <h2 className="mt-1 text-2xl font-black">{mode === 'full' ? '全流程采集设置' : '岗位采集'}</h2>
            <p className="mt-1 text-sm leading-6 text-muted">平台会按队列严格串行执行；每个平台只设置最大页数和排序。</p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} disabled={starting} aria-label="关闭"><X className="h-5 w-5" /></Button>
        </div>

        {mode === 'collect' && <div className="mt-4 rounded-2xl border border-card-border bg-surface p-4">
          <div className="text-sm font-black">继续未完成的 BOSS 采集</div>
          <p className="mt-1 text-xs leading-5 text-muted">沿用原任务的搜索条件，从中断页恢复；已完成的组合不再重复搜索。想查看最新岗位，请使用下方“重新采集”。</p>
          {resumableRuns.length > 0 ? <>
            <div className="mt-3 flex flex-wrap gap-2">
              <Select aria-label="未完成的 BOSS 采集任务" value={resumeRunId} onChange={event => setResumeRunId(event.target.value)}>
                {resumableRuns.map(run => <option key={run.id} value={run.id}>
                  {new Date(run.created_at.replace(' ', 'T') + 'Z').toLocaleString()} · {run.options.platforms.boss.cities.join('、')} · {run.options.platforms.boss.keywords.join('、')} · 每组 {run.options.platforms.boss.max_pages} 页
                </option>)}
              </Select>
              <Button variant="secondary" disabled={Boolean(activeTask) || !resumeRunId || starting} onClick={() => void submit({ resume_run_id: resumeRunId })}>继续采集</Button>
            </div>
            <p className="mt-2 text-xs text-muted">{resumableRuns.find(run => run.id === resumeRunId)?.options.auto_score ? '原任务已开启采集后自动评分，继续采集后也会执行评分。' : '原任务未开启自动评分，继续采集后结束。'}</p>
          </> : <p className="mt-2 text-xs text-muted">暂无可恢复任务。新版本开始的 BOSS 单平台采集会保存进度；旧版本记录需重新采集。</p>}
        </div>}

        {activeTask?.progress?.platforms && (
          <div className="mt-4 rounded-2xl border border-primary/20 bg-secondary p-4">
            <div className="text-sm font-black text-primary">采集进行中</div>
            <div className="mt-3 grid gap-2 md:grid-cols-2">
              {Object.entries(activeTask.progress.platforms).map(([platform, state]) => (
                <div key={platform} className="rounded-xl border border-card-border bg-card p-3 text-sm">
                  <div className="flex items-center justify-between font-black"><span>{PLATFORM_LABELS[platform] || platform}</span><span>新增 {state.new}</span></div>
                  <div className="mt-1 text-xs text-muted">{state.status} · {state.city || '等待'} · {state.keyword || ''} · 第 {state.page || 0}/{state.max_pages || 0} 页</div>
                  <div className="mt-1 text-xs text-muted">扫描 {state.seen || 0} · 重复 {state.duplicate || 0} · 过滤 {state.filtered || 0} · 解析失败 {state.parse_failed || 0} · 保存失败 {state.save_failed || 0}</div>
                  {state.message && <div className="mt-1 text-xs text-primary">{state.message}</div>}
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="mt-5 grid gap-4 lg:grid-cols-2">
          {PLATFORM_IDS.map(platform => {
            const draft = drafts[platform]
            const label = PLATFORM_LABELS[platform]
            const platformCities = platform === 'zhilian' ? zhilianCities : platform === '51job' ? job51Cities : platform === 'liepin' ? liepinCities : []
            return (
              <section key={platform} className={`rounded-2xl border p-4 ${draft.enabled ? 'border-primary/30 bg-surface' : 'border-card-border bg-card opacity-70'}`}>
                <div className="flex items-center justify-between gap-3">
                  <label className="flex items-center gap-2 text-lg font-black"><input type="checkbox" checked={draft.enabled} disabled={mode === 'full' && platform !== 'boss'} onChange={event => togglePlatform(platform, event.target.checked)} className="h-4 w-4 accent-primary" />{label}</label>
                  {draft.enabled && <div className="text-xs font-bold text-primary">队列 {enabledOrder.indexOf(platform) + 1}</div>}
                </div>
                {draft.enabled && <div className="mt-4 space-y-3">
                  <label className="block text-xs font-bold text-muted">关键词（逗号或换行分隔）<Input value={draft.keywords} onChange={event => updateDraft(platform, 'keywords', event.target.value)} placeholder="AI 产品经理, 产品运营" /></label>
                  <label className="block text-xs font-bold text-muted">城市（逗号或换行分隔）<Input list={platform === 'shixiseng' ? undefined : `${platform}-city-options`} value={draft.cities} onChange={event => updateDraft(platform, 'cities', event.target.value)} placeholder={platform === '51job' ? '上海' : platform === 'boss' ? '北京 或 全国' : '北京'} /></label>
                  {platform === 'shixiseng' ? <p className="text-xs text-muted">直接填写城市名或全国，并保持已登录的实习僧标签页打开。</p> : platform !== 'boss' ? <>
                    <datalist id={`${platform}-city-options`}>{platformCities.map(city => <option key={city.code} value={city.name} />)}</datalist>
                    <div className="rounded-xl border border-card-border bg-card px-3 py-2 text-xs text-muted">
                      <div className="font-bold text-foreground">平台城市编码</div>
                      <p className="mt-1">系统只使用已验证的{PLATFORM_SHORT_LABELS[platform]}城市编码，不会猜测。</p>
                      {!!splitValues(draft.cities).length && <div className="mt-2 flex flex-wrap gap-1">
                        {splitValues(draft.cities).map(city => <span key={city} className={`rounded-full px-2 py-1 ${findPlatformCity(city, platformCities) ? 'bg-success-soft text-success' : 'bg-warning-soft text-warning'}`}>
                          {city} · {findPlatformCity(city, platformCities) ? '已自动识别' : '暂未收录'}
                        </span>)}
                      </div>}
                    </div>
                  </> : <>
                    <datalist id={`${platform}-city-options`}><option value="全国" /></datalist>
                    <p className="rounded-xl border border-card-border bg-card px-3 py-2 text-xs text-muted">BOSS 城市编码由系统内置匹配，无需填写；城市填 <span className="font-bold text-foreground">全国</span> 可按关键词搜索全国岗位。</p>
                  </>}
                  <div className="grid grid-cols-2 gap-2">
                    <label className="text-xs font-bold text-muted">最大页数<Input type="number" min={1} max={10} value={draft.maxPages} onChange={event => updateDraft(platform, 'maxPages', event.target.value)} /></label>
                    <label className="text-xs font-bold text-muted">排序<Select value={draft.sort} onChange={event => updateDraft(platform, 'sort', event.target.value)}><option value="default">默认</option>{platform !== '51job' && platform !== 'shixiseng' && <option value="newest">最新</option>}</Select></label>
                  </div>
                </div>}
                {!draft.enabled && mode === 'full' && platform !== 'boss' && <p className="mt-3 text-xs text-muted">当前只支持“岗位采集”，不进入发送全流程。</p>}
              </section>
            )
          })}
        </div>

        <div className="mt-4 rounded-2xl border border-card-border bg-surface p-4">
          <div className="flex items-center justify-between gap-3"><div><div className="text-sm font-black">执行顺序</div><p className="mt-1 text-xs text-muted">平台串行采集；实习僧支持从岗位池打开原站手动投递。</p></div><div className="flex gap-2">{enabledOrder.map((platform, index) => <div key={platform} className="flex items-center gap-1 rounded-full bg-card px-3 py-1 text-xs font-black text-primary"><span>{index + 1}. {PLATFORM_SHORT_LABELS[platform]}</span><button type="button" onClick={() => move(platform, -1)} disabled={index === 0} aria-label="上移"><ArrowUp className="h-3 w-3" /></button><button type="button" onClick={() => move(platform, 1)} disabled={index === enabledOrder.length - 1} aria-label="下移"><ArrowDown className="h-3 w-3" /></button></div>)}</div></div>
        </div>

        {drafts.boss.enabled && <section className="mt-4 border-t border-card-border pt-4">
          <label className="flex items-center justify-between gap-3 text-sm font-bold">城市低产切换<Switch aria-label="城市低产切换" checked={cityPolicy.enabled} onChange={enabled => setCityPolicy(p => ({ ...p, enabled }))} /></label>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="text-xs text-muted">首次检查（分钟）<Input type="number" min={1} max={60} value={cityPolicy.warmup_minutes} onChange={e => setCityPolicy(p => ({ ...p, warmup_minutes: Number(e.target.value) }))} /></label>
            <label className="text-xs text-muted">检查间隔（分钟）<Input type="number" min={1} max={30} value={cityPolicy.window_minutes} onChange={e => setCityPolicy(p => ({ ...p, window_minutes: Number(e.target.value) }))} /></label>
            <label className="text-xs text-muted">窗口最低新增<Input type="number" min={1} max={1000} value={cityPolicy.min_new_jobs} onChange={e => setCityPolicy(p => ({ ...p, min_new_jobs: Number(e.target.value) }))} /></label>
          </div>
        </section>}
        {mode === 'collect' && <section className="mt-4 border-t border-card-border pt-4">
          <label className="flex items-center justify-between gap-3 text-sm font-bold">持续采集<Switch aria-label="持续采集" checked={continuous} onChange={setContinuous} disabled={enabledOrder.join(',') !== 'boss'} /></label>
          {continuous && <label className="mt-3 block text-xs text-muted">会话最长时长（小时）<Input type="number" min={1} max={24} value={durationHours} onChange={e => setDurationHours(Number(e.target.value))} /></label>}
        </section>}
        <label className="mt-4 flex items-center justify-between border-t border-card-border py-4"><span className="text-sm font-black">{mode === 'full' ? '全流程自动评分' : continuous ? '会话结束后评分' : '采集后自动评分'}</span><Switch checked={mode === 'full' || autoScore} onChange={mode === 'full' ? () => undefined : setAutoScore} disabled={mode === 'full'} /></label>
        {error && <div className="mt-3 rounded-xl bg-danger-soft px-3 py-2 text-sm text-danger">{error}</div>}
        <div className="mt-5 flex justify-end gap-2"><Button variant="secondary" onClick={onClose} disabled={starting}>取消</Button><Button onClick={() => void start()} disabled={Boolean(activeTask) || starting}>{starting ? <span className="inline-flex items-center gap-2"><RefreshCw className="h-4 w-4 animate-spin" />启动中…</span> : mode === 'full' ? '开始全流程' : '重新采集'}</Button></div>
      </div>
    </div>
  )
}
