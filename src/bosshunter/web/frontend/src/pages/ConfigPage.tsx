import { useConfig } from '@/hooks/useConfig'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { Slider } from '@/components/ui/slider'
import { TagsInput } from '@/components/ui/tags-input'
import { CityMultiSelect, type CityOption } from '@/components/config/CityMultiSelect'
import { ResumeUploadSection } from '@/components/config/ResumeUploadSection'
import { SendWindowsInput, sendWindowsError } from '@/components/config/SendWindowsInput'
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card'
import { Save, RotateCcw, ChevronDown, ChevronRight, Loader2 } from 'lucide-react'
import { useState, useEffect, useRef } from 'react'
import { EXTERNAL_PLATFORMS, PLATFORM_IDS, PLATFORM_LABELS, PLATFORM_SHORT_LABELS, YUPAO_PAGE_LIMIT_HINT, isPlatformId, type PlatformId, DELIVERY_ONLY_PLATFORMS, PLATFORM_SAFETY_FIELDS, PLATFORM_DELIVERY_NOTICE, PLATFORM_SAFETY_NOTICE, platformSafetyError } from '@/lib/platforms'

const AI_SERVICES = {
  codex_cli: { label: '本机 Codex', provider: 'local_cli', baseUrl: '', defaultModel: '', keyEnv: '' },
  claude_cli: { label: '本机 Claude Code', provider: 'local_cli', baseUrl: '', defaultModel: '', keyEnv: '' },
  anthropic: {
    label: 'Claude / Anthropic',
    provider: 'anthropic',
    baseUrl: '',
    defaultModel: 'claude-sonnet-4-6',
    keyEnv: 'ANTHROPIC_API_KEY',
  },
  deepseek: {
    label: 'DeepSeek',
    provider: 'openai_compatible',
    baseUrl: 'https://api.deepseek.com',
    defaultModel: '',
    keyEnv: 'DEEPSEEK_API_KEY',
  },
  doubao: {
    label: '豆包 / 火山方舟',
    provider: 'openai_compatible',
    baseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    defaultModel: '',
    keyEnv: 'ARK_API_KEY',
  },
  custom: {
    label: '自定义服务（任意兼容模型）',
    provider: 'openai_compatible',
    baseUrl: '',
    defaultModel: '',
    keyEnv: 'OPENAI_API_KEY',
  },
} as const

type AiService = string
type AiPreset = {
  label: string; provider: string; baseUrl: string; defaultModel: string; keyEnv: string
  authMode?: string; tokenLimitField?: string
}

const BOSS_FILTER_OPTIONS = {
  job_type: ['全职', '兼职', '实习'],
  experience: ['经验不限', '应届生', '1年以内', '1-3年', '3-5年', '5-10年', '10年以上', '在校生'],
  degree: ['学历不限', '大专', '本科', '硕士', '博士', '高中', '中专/中技', '初中及以下'],
  scale: ['0-20人', '20-99人', '100-499人', '500-999人', '1000-9999人', '10000人以上'],
  salary: ['3K以下', '3-5K', '5-10K', '10-20K', '20-50K', '50K以上'],
} as const

export default function ConfigPage() {
  const { config, schema, loading, saving, dirty, error, message, updateConfig, saveConfig, resetConfig } = useConfig()
  const windowError = config ? sendWindowsError(config.throttle?.send_windows ?? ['09:00-16:00']) : null
  const safetyError = config ? platformSafetyError(config) : null
  const requestedSection = new URLSearchParams(window.location.search).get('section')
  const sectionAlias = requestedSection === 'throttle' ? 'collection' : requestedSection
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>(() => ({
    profile: true,
    search: true,
    ...(sectionAlias ? { [sectionAlias]: true } : {}),
  }))
  const [aiTest, setAiTest] = useState<{ testing: boolean; ok?: boolean; message?: string }>({ testing: false })
  const [localAiBusy, setLocalAiBusy] = useState(false)
  const localAi = ['codex_cli', 'claude_cli'].includes(config?.ai?.service)
  // The backend registry owns provider choices and endpoints; no frontend vendor allowlist.
  const aiServices: Record<string, AiPreset> = { ...AI_SERVICES }
  for (const [id, preset] of Object.entries(schema?.ai_services || {}) as [string, Record<string, string>][]) {
    aiServices[id] = {
      label: preset.label, provider: preset.provider, baseUrl: preset.base_url,
      defaultModel: preset.default_model || '', keyEnv: preset.key_env,
      authMode: preset.auth_mode, tokenLimitField: preset.token_limit_field,
    }
  }
  const selectedService = config?.ai?.service || (config?.ai?.provider === 'openai_compatible' ? 'custom' : 'anthropic')
  const selectedPreset = aiServices[selectedService] || aiServices.custom
  const selectedProvider = config?.ai?.provider || selectedPreset.provider
  const noAuth = (config?.ai?.auth_mode || selectedPreset.authMode || 'api_key') === 'none'

  const handleLocalAi = async (action: 'authorize' | 'revoke') => {
    if (dirty) {
      setAiTest({ testing: false, ok: false, message: '请先保存当前配置，再验证或撤销授权。' })
      return
    }
    setLocalAiBusy(true)
    setAiTest({ testing: false })
    try {
      const res = await fetch(`/api/config/local-ai/${action}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm: true }),
      })
      const data = await res.json()
      if (!res.ok || !data.success) throw new Error(data.error || '本机 AI 操作失败')
      updateConfig('ai.local_cli_authorized', action === 'authorize', { markDirty: false })
      setAiTest({ testing: false, ok: true, message: data.message })
    } catch (error) {
      setAiTest({ testing: false, ok: false, message: error instanceof Error ? error.message : '本机 AI 操作失败' })
    } finally {
      setLocalAiBusy(false)
    }
  }
  const [modelList, setModelList] = useState<{ loading: boolean; models: string[]; message?: string; error?: boolean }>({ loading: false, models: [] })
  const modelRequest = useRef<AbortController | null>(null)
  const [cityOptions, setCityOptions] = useState<CityOption[]>([])
  const [externalCities, setExternalCities] = useState<Partial<Record<PlatformId, CityOption[]>>>({})
  const [cityRefreshing, setCityRefreshing] = useState(false)
  const [cityMessage, setCityMessage] = useState('')

  useEffect(() => {
    setModelList({ loading: false, models: [] })
    return () => modelRequest.current?.abort()
  }, [config?.ai?.service, config?.ai?.provider, config?.ai?.auth_mode, config?.ai?.base_url, config?.ai?.api_key, config?.ai?.api_key_masked, config?.ai?.auth_token_masked, config?.ai?.clear_credentials])

  const handleFetchModels = async () => {
    modelRequest.current?.abort()
    const controller = new AbortController()
    modelRequest.current = controller
    setModelList({ loading: true, models: [] })
    try {
      const res = await fetch('/api/config/models', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ai: config?.ai || {} }),
        signal: controller.signal,
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || '获取模型列表失败')
      if (!Array.isArray(data.models) || !data.models.every((model: unknown) => typeof model === 'string')) {
        throw new Error('模型列表格式不正确，可手动填写模型 ID')
      }
      if (!controller.signal.aborted) setModelList({
        loading: false,
        models: data.models,
        message: data.models.length ? `已获取 ${data.models.length} 个模型，请选择或继续手动填写。` : '服务商未返回可用模型，可手动填写模型 ID。',
      })
    } catch (error) {
      if (!controller.signal.aborted) setModelList({ loading: false, models: [], error: true, message: error instanceof Error ? error.message : '获取模型列表失败，请重试' })
    }
  }

  useEffect(() => {
    fetch('/api/cities', { cache: 'no-store' })
      .then(r => r.json())
      .then(data => {
        if (Array.isArray(data.cities)) setCityOptions(data.cities)
        if (!data.ok) setCityMessage(data.error || '本地城市列表读取失败')
      })
      .catch(() => setCityMessage('本地城市列表读取失败'))
    let cancelled = false
    for (const platform of EXTERNAL_PLATFORMS) {
      fetch(`/api/cities?platform=${platform}`, { cache: 'no-store' })
        .then(response => response.json())
        .then(data => {
          if (!cancelled && Array.isArray(data.cities)) {
            setExternalCities(previous => ({ ...previous, [platform]: data.cities }))
          }
        })
        .catch(() => {})
    }
    return () => { cancelled = true }
  }, [])

  const toggleSection = (key: string) => {
    setExpandedSections(prev => ({ ...prev, [key]: !prev[key] }))
  }

  const handleAiTest = async () => {
    if (dirty) {
      setAiTest({ testing: false, ok: false, message: '请先保存当前配置，再测试 AI 连接。' })
      return
    }
    setAiTest({ testing: true })
    try {
      const res = await fetch('/api/diagnostics/ai', { cache: 'no-store' })
      const data = await res.json()
      const check = Array.isArray(data.checks) ? data.checks[0] : null
      setAiTest({
        testing: false,
        ok: Boolean(res.ok && data.ok),
        message: check ? `${check.message}：${check.detail}` : (data.messages?.[0] || 'AI 接口未返回检测结果'),
      })
    } catch {
      setAiTest({ testing: false, ok: false, message: '无法连接本地检测接口，请确认 BossHunter 后端正在运行。' })
    }
  }

  const handleAiServiceChange = (service: AiService) => {
    const currentService = (config?.ai?.service || (config?.ai?.provider === 'openai_compatible' ? 'custom' : 'anthropic')) as AiService
    if (service === currentService) return
    if (
      (config?.ai?.api_key || config?.ai?.api_key_masked || config?.ai?.auth_token_masked)
      && !window.confirm('切换 AI 服务商会清除当前保存的 AI 凭证，是否继续？')
    ) {
      return
    }
    const preset = aiServices[service]
    updateConfig('ai.service', service)
    updateConfig('ai.provider', preset.provider)
    updateConfig('ai.base_url', preset.baseUrl)
    updateConfig('ai.model', preset.defaultModel)
    updateConfig('ai.auth_mode', preset.authMode || 'api_key')
    updateConfig('ai.token_limit_field', preset.tokenLimitField || 'max_tokens')
    updateConfig('ai.thinking', 'off')
    updateConfig('ai.api_key', '')
    updateConfig('ai.api_key_masked', '')
    updateConfig('ai.auth_token_masked', '')
    updateConfig('ai.clear_credentials', true)
    updateConfig('ai.local_cli_authorized', false)
    setAiTest({ testing: false })
  }

  const handleCityRefresh = async () => {
    setCityRefreshing(true)
    setCityMessage('')
    try {
      const res = await fetch('/api/cities/refresh', { method: 'POST' })
      const data = await res.json()
      if (Array.isArray(data.cities)) setCityOptions(data.cities)
      if (!res.ok || !data.ok) throw new Error(data.error || '刷新失败，继续使用本地城市列表')
      setCityMessage(`已刷新 ${data.count} 个城市。`)
    } catch (error) {
      setCityMessage(error instanceof Error ? error.message : '刷新失败，继续使用本地城市列表')
    } finally {
      setCityRefreshing(false)
    }
  }

  const platformSearch = (platform: PlatformId) => {
    const legacy = platform === 'boss' && config?.search && typeof config.search === 'object' ? config.search : {}
    const specific = config?.platforms?.[platform]?.search && typeof config.platforms[platform].search === 'object'
      ? config.platforms[platform].search
      : {}
    return {
      ...legacy,
      ...specific,
      filters: { ...(legacy.filters || {}), ...(specific.filters || {}) },
      keywords: specific.keywords?.length ? specific.keywords : legacy.keywords,
      cities: specific.cities?.length ? specific.cities : legacy.cities,
      city_codes: Object.keys(specific.city_codes || {}).length ? specific.city_codes : legacy.city_codes,
      max_pages: specific.max_pages || legacy.max_pages || (platform === 'boss' ? 3 : 1),
      sort: specific.sort || legacy.sort || 'default',
    }
  }

  const updatePlatformSearch = (platform: PlatformId, key: string, value: any) => {
    updateConfig(`platforms.${platform}.search.${key}`, value)
    if (platform === 'boss') updateConfig(`search.${key}`, value)
  }

  const updateBossFilter = (search: any, key: keyof typeof BOSS_FILTER_OPTIONS | 'industry', value: string, multiple = true) => {
    const current = Array.isArray(search.filters?.[key]) ? search.filters[key] : []
    const next = multiple
      ? (current.includes(value) ? current.filter((item: string) => item !== value) : [...current, value])
      : (value ? [value] : [])
    updatePlatformSearch('boss', `filters.${key}`, next)
  }

  const updatePlatformCities = (platform: PlatformId, cities: string[]) => {
    const platformCityOptions = externalCities[platform] ?? []
    const cityCodes = platform !== 'boss'
      ? Object.fromEntries(cities.map(city => {
        const found = platformCityOptions.find(option => option.name.replace(/市$/, '') === city.replace(/市$/, ''))
        return [city, found?.code || '']
      }).filter(([, code]) => code))
      : Object.fromEntries(cityOptions.filter(city => cities.includes(city.name)).map(city => [city.name, city.code]))
    updatePlatformSearch(platform, 'cities', cities)
    updatePlatformSearch(platform, 'city_codes', cityCodes)
    if (platform === 'boss') updateConfig('profile.target_cities', cities)
  }

  const setPlatformEnabled = (platform: PlatformId, enabled: boolean) => {
    updateConfig(`platforms.${platform}.enabled`, enabled)
    const currentOrder: PlatformId[] = Array.isArray(config?.collection?.default_order)
      ? config.collection.default_order.filter((item: unknown): item is PlatformId => isPlatformId(item))
      : ['boss'] as PlatformId[]
    const nextOrder = enabled
      ? [...currentOrder, ...(!currentOrder.includes(platform) ? [platform] : [])]
      : currentOrder.filter(item => item !== platform)
    updateConfig('collection.default_order', nextOrder.length ? nextOrder : ['boss'])
  }

  const setCollectionOrder = (value: string) => {
    const enabled = PLATFORM_IDS.filter(platform => (config?.platforms?.[platform]?.enabled ?? platform === 'boss'))
    const requested = value.split(',').filter((item): item is PlatformId => isPlatformId(item))
    const next = [...requested, ...enabled.filter(platform => !requested.includes(platform))]
    updateConfig('collection.default_order', next.length ? next : ['boss'])
  }

  if (loading) {
    return <div className="flex items-center justify-center h-full text-muted text-sm">加载中...</div>
  }

  if (error || !config) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="max-w-md rounded-2xl border border-card-border bg-surface p-6 text-center">
          <div className="text-sm font-black text-foreground">配置加载失败</div>
          <p className="mt-2 text-xs leading-6 text-muted">
            请确认后端服务已启动：在项目根目录运行 bosshunter web，或启动 127.0.0.1:8686 后刷新页面。
          </p>
          {error && <p className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</p>}
          <Button className="mt-4" size="sm" onClick={resetConfig}>重试</Button>
        </div>
      </div>
    )
  }

  const bossSearchEstimate = platformSearch('boss')
  const bossEstimateKeywords = Array.isArray(bossSearchEstimate.keywords) ? bossSearchEstimate.keywords : []
  const bossEstimateCities = Array.isArray(bossSearchEstimate.cities) && bossSearchEstimate.cities.length
    ? bossSearchEstimate.cities
    : (config.profile?.target_cities || [])
  const bossEstimateMaxPages = Math.max(Number(bossSearchEstimate.max_pages) || 1, 1)
  const bossTheoreticalPages = bossEstimateKeywords.length * bossEstimateCities.length * bossEstimateMaxPages
  const bossDailySearchLimit = Math.max(Number(config.collection?.daily_search_page_limit) || 60, 1)
  const bossTheoreticalExceedsLimit = bossTheoreticalPages > bossDailySearchLimit
  const guidePlatform = PLATFORM_IDS
    .find(platform => config.platforms?.[platform]?.enabled ?? platform === 'boss')

  return (
    <fieldset disabled={localAiBusy} className="h-full min-w-0 overflow-y-auto space-y-4 pr-4">
        {/* Actions bar */}
        <div className="flex items-center justify-between sticky top-0 bg-background z-10 py-2">
          <div className="flex items-center gap-2">
            {dirty && <span className="text-xs text-warning">有未保存的更改</span>}
            {message && (
              <span className={`text-xs ${message.type === 'success' ? 'text-success' : 'text-danger'}`}>
                {message.text}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={resetConfig}><RotateCcw className="w-3 h-3 mr-1" />重置</Button>
            <Button data-tour="config-save" size="sm" onClick={saveConfig} disabled={saving || !dirty || !!windowError || !!safetyError}><Save className="w-3 h-3 mr-1" />{saving ? '保存中...' : '保存'}</Button>
          </div>
        </div>

        {windowError && <p className="text-xs text-danger">发送时间窗口有误，请展开「安全设置」修正后保存：{windowError}</p>}

        {safetyError && <p role="alert" className="text-xs text-danger">{safetyError}，请展开「安全设置」修正后保存。</p>}

        {/* Profile Section */}
        <SectionCard title="个人信息" sectionKey="profile" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <div data-tour="resume-upload">
              <ResumeUploadSection
                currentResumePath={config.profile?.resume_path || ''}
                updateConfig={updateConfig}
              />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Field label="最高学历">
                <Select value={config.profile?.education || ''} onChange={e => updateConfig('profile.education', e.target.value)}>
                  <option value="">未设置</option>
                  <option value="博士">博士</option>
                  <option value="硕士">硕士</option>
                  <option value="本科">本科</option>
                  <option value="大专">大专</option>
                  <option value="其他">其他</option>
                </Select>
              </Field>
              <Field label="求职招聘类型">
                <Select value={config.profile?.recruitment_type || ''} onChange={e => updateConfig('profile.recruitment_type', e.target.value)}>
                  <option value="">未设置</option>
                  <option value="campus">校招</option>
                  <option value="experienced">社招</option>
                  <option value="both">校招、社招均可</option>
                </Select>
              </Field>
            </div>
            <div className="flex items-center justify-between gap-3">
              <div>
                <label className="text-xs text-foreground">AI 生成招呼语</label>
                <p className="mt-1 text-xs text-muted">关闭后使用你填写的固定文案，发送仍需确认。</p>
              </div>
              <Switch
                aria-label="AI 生成招呼语"
                checked={config.profile?.ai_greeting_enabled ?? true}
                onChange={value => updateConfig('profile.ai_greeting_enabled', value)}
              />
            </div>
            {(config.profile?.ai_greeting_enabled ?? true) === false && (
              <Field label="固定招呼语">
                <textarea
                  aria-label="固定招呼语"
                  value={config.profile?.fixed_greeting || ''}
                  onChange={e => updateConfig('profile.fixed_greeting', e.target.value)}
                  placeholder="填写你希望使用的招呼语"
                  rows={3}
                  maxLength={300}
                  className="w-full resize-y rounded-md border border-card-border bg-surface px-3 py-2 text-sm text-foreground outline-none focus:border-primary"
                />
                <p className="mt-1 text-xs text-muted">保存后，新生成时原样使用，不调用 AI。已有文案保留，可逐条编辑。</p>
              </Field>
            )}
            {(config.profile?.ai_greeting_enabled ?? true) && <Field label="招呼语偏好">
              <textarea
                value={config.profile?.greeting_preference || ''}
                onChange={e => updateConfig('profile.greeting_preference', e.target.value)}
                placeholder="例如：语气简洁；不要主动询问薪资；不要提能否出差"
                rows={3}
                maxLength={500}
                className="w-full resize-y rounded-md border border-card-border bg-surface px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted focus:border-primary"
              />
              <p className="mt-1 text-xs text-muted">仅补充语气和内容偏好，不能覆盖真实简历与安全规则。</p>
            </Field>}
            <NumberRangeField
              label="期望薪资范围（K）"
              minValue={config.profile?.salary_min ?? 0}
              maxValue={config.profile?.salary_max ?? 0}
              onMinChange={value => updateConfig('profile.salary_min', value)}
              onMaxChange={value => updateConfig('profile.salary_max', value)}
              min={0}
              max={200}
            />
            <Field label={`薪资上限放宽倍数：${config.profile?.salary_ceil_ratio ?? 1.5}`}>
              <Slider
                value={config.profile?.salary_ceil_ratio ?? 1.5}
                onChange={value => updateConfig('profile.salary_ceil_ratio', value)}
                min={1}
                max={5}
                step={0.1}
              />
              <p className="mt-1 text-xs text-muted">按岗位薪资区间下限判断；下限超过最高薪资 × 放宽倍数时会在 AI 评分前跳过。</p>
            </Field>
            <div className="flex items-center justify-between rounded-xl border border-card-border bg-surface px-3 py-2">
              <div>
                <label className="text-xs text-foreground">过滤面议/无法解析薪资</label>
                <p className="mt-1 text-xs text-muted">{config.profile?.allow_internship ? '已接受实习，自动关闭此过滤，避免日薪岗位被误排除。' : '关闭后这类岗位会保留给 AI 综合判断。'}</p>
              </div>
              <Switch aria-label="过滤面议/无法解析薪资" checked={config.profile?.allow_internship ? false : (config.profile?.filter_unparsed_salary ?? true)} disabled={config.profile?.allow_internship === true} onChange={v => updateConfig('profile.filter_unparsed_salary', v)} />
            </div>
            <Field label="排除关键词">
              <TagsInput value={config.profile?.deal_breakers || []} onChange={v => updateConfig('profile.deal_breakers', v)} placeholder="如：外包、996" />
            </Field>
            <Field label="JD 排除关键词">
              <TagsInput value={config.profile?.jd_deal_breakers || []} onChange={v => updateConfig('profile.jd_deal_breakers', v)} placeholder="如：需频繁出差、纯销售" />
              <p className="mt-1 text-xs text-muted">完整 JD 含这些词时会在 AI 评分前跳过。</p>
            </Field>
            <Field label="屏蔽公司">
              <TagsInput value={config.profile?.blocked_companies || []} onChange={v => updateConfig('profile.blocked_companies', v)} placeholder="输入公司名称或关键词" />
              <p className="mt-1 text-xs text-muted">公司名包含这些词时不采集，也不会进入 AI 评分。</p>
            </Field>
            <div className="flex items-center justify-between">
              <label className="text-xs text-foreground">接受实习/管培岗位</label>
              <Switch aria-label="接受实习/管培岗位" checked={config.profile?.allow_internship ?? false} onChange={v => {
                updateConfig('profile.allow_internship', v)
                if (v) updateConfig('profile.filter_unparsed_salary', false)
              }} />
            </div>
          </div>
        </SectionCard>

        {/* Search Section */}
        <SectionCard title="搜索设置" sectionKey="search" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <p className="rounded-xl border border-card-border bg-surface px-3 py-2 text-xs leading-5 text-muted">
              {PLATFORM_DELIVERY_NOTICE}
            </p>
            {PLATFORM_IDS.map(platform => {
              const search = platformSearch(platform)
              const label = PLATFORM_LABELS[platform]
              const platformCityOptions = externalCities[platform] ?? []
              const enabled = config.platforms?.[platform]?.enabled ?? platform === 'boss'
              const cities = Array.isArray(search.cities) && search.cities.length
                ? search.cities
                : platform === 'boss' ? (config.profile?.target_cities || []) : []
              const cityInput = cities.join(', ')
              const bossFilters = search.filters && typeof search.filters === 'object' ? search.filters : {}
              return (
                <div key={platform} data-tour={!guidePlatform && platform === 'boss' ? 'search-city' : undefined} className={`rounded-2xl border p-4 ${enabled ? 'border-primary/30 bg-surface' : 'border-card-border bg-card opacity-70'}`}>
                  <div data-tour={!guidePlatform && platform === 'boss' ? 'search-keywords' : undefined} className="flex items-center justify-between gap-3">
                    <label className="flex items-center gap-2 text-sm font-black text-foreground">
                      <input type="checkbox" checked={enabled} onChange={event => setPlatformEnabled(platform, event.target.checked)} className="h-4 w-4 accent-primary" />
                      {label}
                    </label>
                    <span className="text-xs text-muted">{enabled ? '已启用' : '未启用'}</span>
                  </div>
                  {enabled && <div className="mt-4 space-y-3">
                    <Field label="搜索关键词" dataTour={platform === guidePlatform ? 'search-keywords' : undefined} hint={platform === 'boss' ? '输入岗位后请按回车键确认，多岗位用","隔开，否则配置无法保存。' : undefined}>
                      <TagsInput value={Array.isArray(search.keywords) ? search.keywords : []} onChange={value => updatePlatformSearch(platform, 'keywords', value)} placeholder="如：人力、产品运营" />
                    </Field>
                    <Field label="搜索城市" dataTour={platform === guidePlatform && platform !== 'boss' ? 'search-city' : undefined}>
                      {platform === 'boss' ? <CityMultiSelect
                        tourTarget={platform === guidePlatform ? 'search-city' : undefined}
                        options={cityOptions}
                        value={cities}
                        onChange={value => updatePlatformCities(platform, value)}
                        onRefresh={handleCityRefresh}
                        refreshing={cityRefreshing}
                        message={cityMessage}
                      /> : <>
                        <Input list={`config-${platform}-city-options`} value={cityInput} onChange={event => updatePlatformCities(platform, event.target.value.split(/[,，]/).map(value => value.trim()).filter(Boolean))} placeholder={platform === '51job' ? '如：上海' : '如：深圳'} />
                        <datalist id={`config-${platform}-city-options`}>{platformCityOptions.map(city => <option key={city.code} value={city.name} />)}</datalist>
                        <p className="mt-1 text-xs text-muted">{PLATFORM_SHORT_LABELS[platform]}可选 {platformCityOptions.length} 个地区。</p>
                        {!!cities.length && <div className="mt-2 flex flex-wrap gap-1">{cities.map((city: string) => {
                          const matched = platformCityOptions.find(option => option.name.replace(/市$/, '') === city.replace(/市$/, ''))
                          return <span key={city} className={`rounded-full px-2 py-1 text-xs ${matched ? 'bg-success-soft text-success' : 'bg-warning-soft text-warning'}`}>{city} · {matched ? '已自动识别' : '暂未收录'}</span>
                        })}</div>}
                      </>}
                    </Field>
                    <div className="grid gap-3 md:grid-cols-2">
                      <Field label="最大页数" hint={platform === 'yupao' ? YUPAO_PAGE_LIMIT_HINT : undefined}>
                        <Input type="number" disabled={platform === 'yupao'} value={platform === 'yupao' ? 1 : search.max_pages || (platform === 'boss' ? 3 : 1)} onChange={event => updatePlatformSearch(platform, 'max_pages', Number(event.target.value))} min={1} max={10} />
                        {platform === 'boss' && bossTheoreticalPages > 0 && (
                          <p className={`mt-1 rounded-lg px-3 py-2 text-xs ${bossTheoreticalExceedsLimit ? 'bg-warning-soft font-bold text-warning' : 'bg-success-soft text-success'}`}>
                            理论最多 {bossTheoreticalPages} 页（{bossEstimateKeywords.length} 个关键词 × {bossEstimateCities.length} 个城市 × {bossEstimateMaxPages} 页）。
                            {bossTheoreticalExceedsLimit
                              ? ` 已超过每日 ${bossDailySearchLimit} 页上限，到达上限后会提示并停止 BOSS 当前轮。`
                              : ` 未超过每日 ${bossDailySearchLimit} 页上限。`}
                          </p>
                        )}
                      </Field>
                      <Field label="排序">
                        <Select value={search.sort || 'default'} onChange={event => updatePlatformSearch(platform, 'sort', event.target.value)}>
                          <option value="default">默认</option>
                          {(platform === 'boss' || platform === 'zhilian' || platform === 'liepin') && <option value="newest">最新</option>}
                        </Select>
                      </Field>
                    </div>
                    {platform === 'boss' && <div className="space-y-3 border-t border-card-border pt-3">
                      <label className="flex items-center justify-between text-sm font-bold">城市低产切换<Switch checked={search.city_yield_policy?.enabled ?? true} onChange={enabled => updatePlatformSearch('boss', 'city_yield_policy', { warmup_minutes: 10, window_minutes: 5, min_new_jobs: 5, ...search.city_yield_policy, enabled })} /></label>
                      <div className="grid gap-3 sm:grid-cols-3">{([{ key: 'warmup_minutes', label: '首次检查（分钟）', initial: 10, max: 60 }, { key: 'window_minutes', label: '检查间隔（分钟）', initial: 5, max: 30 }, { key: 'min_new_jobs', label: '窗口最低新增', initial: 5, max: 1000 }]).map(field => <Field key={field.key} label={field.label}><Input type="number" min={1} max={field.max} value={search.city_yield_policy?.[field.key] ?? field.initial} onChange={event => updatePlatformSearch('boss', 'city_yield_policy', { enabled: true, warmup_minutes: 10, window_minutes: 5, min_new_jobs: 5, ...search.city_yield_policy, [field.key]: Number(event.target.value) })} /></Field>)}</div>
                    </div>}
                    {platform === 'boss' && <div className="space-y-3 rounded-xl border border-card-border bg-card p-3">
                      <p className="text-xs font-black text-foreground">BOSS 搜索筛选（可选）</p>
                      <div className="grid gap-3 md:grid-cols-2">
                        <Field label="职位类型">
                          <Select value={Array.isArray(bossFilters.job_type) ? bossFilters.job_type[0] || '' : ''} onChange={event => updateBossFilter(search, 'job_type', event.target.value, false)}>
                            <option value="">不限</option>
                            {BOSS_FILTER_OPTIONS.job_type.map(option => <option key={option} value={option}>{option}</option>)}
                          </Select>
                        </Field>
                        <Field label="薪资范围">
                          <Select value={Array.isArray(bossFilters.salary) ? bossFilters.salary[0] || '' : ''} onChange={event => updateBossFilter(search, 'salary', event.target.value, false)}>
                            <option value="">不限</option>
                            {BOSS_FILTER_OPTIONS.salary.map(option => <option key={option} value={option}>{option}</option>)}
                          </Select>
                        </Field>
                      </div>
                      {(['experience', 'degree', 'scale'] as const).map(key => {
                        const labels = { experience: '工作经验', degree: '学历要求', scale: '公司规模' }
                        const selected: string[] = Array.isArray(bossFilters[key]) ? bossFilters[key] : []
                        return <Field key={key} label={labels[key]}>
                          <div className="flex flex-wrap gap-1.5">
                            {BOSS_FILTER_OPTIONS[key].map(option => <button
                              key={option}
                              type="button"
                              onClick={() => updateBossFilter(search, key, option)}
                              className={`rounded-full border px-2.5 py-1 text-xs font-bold ${selected.includes(option) ? 'border-primary bg-secondary text-primary' : 'border-card-border bg-card text-muted hover:border-primary/40'}`}
                            >{option}</button>)}
                          </div>
                        </Field>
                      })}
                      <Field label="行业编码">
                        <TagsInput
                          value={Array.isArray(bossFilters.industry) ? bossFilters.industry : []}
                          onChange={value => updatePlatformSearch('boss', 'filters.industry', value)}
                          placeholder="输入 BOSS 行业数字编码后按回车"
                        />
                        <p className="mt-1 text-xs text-muted">只接受数字编码；无效内容会被安全忽略。</p>
                      </Field>
                      <Field label="HR 活跃度（本地过滤）">
                        <Select
                          aria-label="HR 活跃度过滤"
                          value={String(config.profile?.hr_active_max_days ?? 0)}
                          onChange={event => updateConfig('profile.hr_active_max_days', Number(event.target.value))}
                        >
                          <option value="0">不限（保留所有活跃度）</option>
                          <option value="7">7 天内（刚刚 / 今日 / 本周）</option>
                          <option value="14">14 天内（含 2 周内）</option>
                          <option value="30">30 天内（含本月）</option>
                          <option value="60">60 天内（含 2 月内）</option>
                          <option value="90">90 天内（含 3 月内）</option>
                          <option value="180">180 天内（含近半年）</option>
                        </Select>
                        <p className="mt-1 text-xs text-muted">BOSS 搜索本身没有活跃度参数：系统读取详情页的 HR 活跃时间后本地过滤，超过所选天数的岗位不会入库，也不参与 AI 评分。未显示活跃度的岗位会保留。</p>
                      </Field>
                    </div>}
                  </div>}
                </div>
              )
            })}
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="默认执行顺序">
                <Select value={Array.isArray(config.collection?.default_order) ? config.collection.default_order.join(',') : 'boss'} onChange={event => setCollectionOrder(event.target.value)}>
                  <option value="boss">BOSS 直聘</option>
                  <option value="zhilian">智联招聘</option>
                  <option value="boss,zhilian">BOSS 直聘 → 智联招聘</option>
                  <option value="zhilian,boss">智联招聘 → BOSS 直聘</option>
                  <option value="51job">前程无忧</option>
                  <option value="liepin">猎聘</option>
                  <option value="yupao">鱼泡直聘</option>
                  {Array.isArray(config.collection?.default_order) && config.collection.default_order.length > 1 && !['boss,zhilian', 'zhilian,boss', 'boss,zhilian,51job', 'boss,zhilian,51job,liepin'].includes(config.collection.default_order.join(',')) && (
                    <option value={config.collection.default_order.join(',')}>{config.collection.default_order.map((id: string) => PLATFORM_SHORT_LABELS[id]).join(' → ')}</option>
                  )}
                  <option value="boss,zhilian,51job">BOSS → 智联 → 前程无忧</option>
                  <option value="boss,zhilian,51job,liepin">BOSS → 智联 → 前程无忧 → 猎聘</option>
                </Select>
              </Field>
              <div className="flex items-center justify-between rounded-xl border border-card-border bg-surface px-3 py-2 text-xs font-bold text-muted">
                采集后自动评分
                <Switch checked={config.collection?.auto_score_default ?? false} onChange={value => updateConfig('collection.auto_score_default', value)} />
              </div>
            </div>
          </div>
        </SectionCard>

        {/* Scoring Section */}
        <SectionCard title="评分设置" sectionKey="scoring" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <Field label={`通过阈值: ${config.scoring?.threshold || 60}`}>
              <Slider value={config.scoring?.threshold || 60} onChange={v => updateConfig('scoring.threshold', v)} min={0} max={100} />
            </Field>
            <Field label="每轮最大候选数">
              <Input type="number" value={config.scoring?.max_candidates || 20} onChange={e => updateConfig('scoring.max_candidates', Number(e.target.value))} min={1} max={100} />
            </Field>
          </div>
        </SectionCard>

        {/* AI Section */}
        <SectionCard title="AI 设置" sectionKey="ai" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <Field label="提供商" dataTour="ai-fields">
              <Select aria-label="AI 服务商" disabled={localAiBusy}
                value={selectedService}
                onChange={e => handleAiServiceChange(e.target.value as AiService)}
              >
                <optgroup label="模型服务">
                  {Object.entries(aiServices).filter(([, preset]) => preset.provider !== 'local_cli').map(([value, preset]) => (
                    <option key={value} value={value}>{preset.label}</option>
                  ))}
                </optgroup>
                <optgroup label="本机 AI 工具（可选）">
                  {Object.entries(aiServices).filter(([, preset]) => preset.provider === 'local_cli').map(([value, preset]) => (
                    <option key={value} value={value} disabled={schema?.ai_services?.[value]?.provider !== 'local_cli'}>{preset.label}</option>
                  ))}
                </optgroup>
              </Select>
              {schema?.ai_services?.codex_cli?.provider !== 'local_cli' && (
                <p className="mt-1 text-xs text-muted">当前后端未提供本机 Codex。请更新并重启 BossHunter 后端，再刷新本页。</p>
              )}
              {!localAi && <p className="mt-1 text-xs text-muted">
                {noAuth ? '当前接口无需认证，不会读取或发送保存的 Key 和环境变量凭据。' : `自动填写服务地址，也可使用环境变量 ${selectedProvider === 'anthropic' ? 'ANTHROPIC_API_KEY' : selectedPreset.keyEnv}。地址和模型均可修改。`}
              </p>}
              <p className="mt-1 text-xs text-muted">其他服务商可选择“自定义服务”，通过兼容协议接入，不限制模型 ID 或部署设备。</p>
            </Field>
            {selectedService === 'custom' && <Field label="接口协议">
              <Select aria-label="接口协议" value={selectedProvider} onChange={e => {
                updateConfig('ai.provider', e.target.value)
                if (e.target.value === 'anthropic') updateConfig('ai.auth_mode', 'api_key')
                setAiTest({ testing: false })
              }}>
                <option value="openai_compatible">OpenAI 兼容（Chat Completions）</option>
                <option value="anthropic">Anthropic 兼容（Messages）</option>
              </Select>
            </Field>}
            {localAi && <div className="rounded-xl border border-primary/20 p-4 space-y-3">
              <p className="text-sm">先在终端安装并登录对应工具，再保存本页配置，点击“验证并授权”。</p>
              <p className="text-xs text-muted">Codex 的模型名称留空时，使用其配置文件中已选择的模型；若尚未配置模型，请填写账号可用的模型 ID。</p>
              <p className="text-xs text-muted">请先在终端登录所选工具。验证和任务调用均使用工具自身的登录状态，不继承启动环境中的 API Key、网关地址或代理设置。</p>
              <p className="text-xs text-muted">验证会发送一条简短测试请求，消耗少量额度。授权后，该工具会接收任务所需的简历和岗位文本，并可能发送至其模型服务。</p>
              <p role="status" className="text-xs text-muted">{config.ai?.local_cli_authorized ? '已验证并授权' : '尚未验证授权'}。工具、模型或登录目录变更后需要重新授权。</p>
              <div className="flex gap-2">
                <Button type="button" disabled={localAiBusy || dirty} onClick={() => handleLocalAi('authorize')}>
                  {localAiBusy ? '处理中…' : '验证并授权'}
                </Button>
                <Button type="button" variant="secondary" disabled={localAiBusy || dirty || !config.ai?.local_cli_authorized} onClick={() => handleLocalAi('revoke')}>撤销授权</Button>
              </div>
              {dirty && <p className="text-xs text-muted">请先保存配置，再验证授权。</p>}
            </div>}
            <Field label="模型名称">
              <div className="flex flex-wrap gap-2">
                <Input aria-label="模型名称" disabled={localAiBusy} className="min-w-0 flex-1 basis-40" value={config.ai?.model || ''} onChange={e => {
                  updateConfig('ai.model', e.target.value)
                  if (localAi) updateConfig('ai.local_cli_authorized', false)
                  setAiTest({ testing: false })
                }} placeholder={localAi ? '留空使用工具默认模型' : '填写服务商当前支持的模型 ID'} />
                {!localAi && <Button type="button" variant="secondary" disabled={modelList.loading} onClick={handleFetchModels}>
                  {modelList.loading && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
                  {modelList.loading ? '获取中…' : '获取模型列表'}
                </Button>}
              </div>
              {modelList.models.length > 0 && (
                <Select aria-label="可用模型" className="mt-2 pr-8 appearance-auto" value={modelList.models.includes(config.ai?.model) ? config.ai.model : ''} onChange={e => {
                  updateConfig('ai.model', e.target.value)
                  setAiTest({ testing: false })
                }}>
                  <option value="" disabled>请选择模型</option>
                  {modelList.models.map(model => <option key={model} value={model}>{model}</option>)}
                </Select>
              )}
              {!localAi && <p role="status" className={`mt-1 text-xs ${modelList.error ? 'text-danger' : 'text-muted'}`}>
                {modelList.message || '按当前 Base URL 和 API Key 获取，无需先保存配置。'}
              </p>}
            </Field>
            {!localAi && <>
            <Field label="认证方式">
              <Select aria-label="认证方式" value={noAuth ? 'none' : 'api_key'} onChange={e => {
                updateConfig('ai.auth_mode', e.target.value)
                setAiTest({ testing: false })
              }}>
                <option value="api_key">API Key / Bearer Token</option>
                {selectedProvider === 'openai_compatible' && <option value="none">无需认证（服务端允许时）</option>}
              </Select>
            </Field>
            {!noAuth && <Field label="API Key">
              <Input type="password" value={config.ai?.api_key || ''} onChange={e => {
                updateConfig('ai.api_key', e.target.value)
                setAiTest({ testing: false })
              }} placeholder={config.ai?.api_key_masked || '也可通过环境变量设置'} />
              <p className="mt-1 text-xs text-muted">填写后优先生效；留空时才读取环境变量。</p>
            </Field>}
            <Field label="Base URL">
              <Input aria-label="Base URL" value={config.ai?.base_url || ''} onChange={e => {
                updateConfig('ai.base_url', e.target.value)
                setAiTest({ testing: false })
              }} placeholder="留空使用默认" />
              <p className="mt-1 text-xs text-muted">填写后优先生效；留空时使用环境变量或服务商默认地址。</p>
            </Field>
            {selectedProvider === 'openai_compatible' && <Field label="输出 Token 参数">
              <Select aria-label="输出 Token 参数" value={config.ai?.token_limit_field || selectedPreset.tokenLimitField || 'max_tokens'} onChange={e => updateConfig('ai.token_limit_field', e.target.value)}>
                <option value="max_tokens">max_tokens（通用兼容接口）</option>
                <option value="max_completion_tokens">max_completion_tokens（部分推理模型）</option>
              </Select>
            </Field>}
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Thinking 模式">
                <Select
                  value={config.ai?.thinking || 'auto'}
                  onChange={e => updateConfig('ai.thinking', e.target.value)}
                >
                  <option value="auto">自动兼容（推荐）</option>
                  <option value="disabled">强制关闭</option>
                  <option value="enabled">强制开启</option>
                  <option value="off">不发送参数</option>
                </Select>
                <p className="mt-1 text-xs text-muted">自动模式优先获取纯文本；接口不支持 thinking 参数时会安全回退。</p>
              </Field>
              <Field label="Thinking 预算 Token">
                <Input
                  type="number"
                  value={config.ai?.thinking_budget || 2048}
                  onChange={e => updateConfig('ai.thinking_budget', Number(e.target.value))}
                  min={1024}
                  max={32768}
                  disabled={(config.ai?.thinking || 'auto') !== 'enabled'}
                />
              </Field>
            </div>
            </>}
            <Field label="AI 请求超时 (秒)">
              <Input
                type="number"
                value={config.ai?.timeout_seconds || 180}
                onChange={e => updateConfig('ai.timeout_seconds', Number(e.target.value))}
                min={5}
                max={600}
              />
            </Field>
            <Field label="AI 评分并发数">
              <Select
                value={String(config.ai?.scoring_concurrency || 1)}
                onChange={e => updateConfig('ai.scoring_concurrency', Number(e.target.value))}
              >
                {[1, 2, 3].map(value => <option key={value} value={value}>{value}</option>)}
              </Select>
              <p className="mt-1 text-xs text-muted">默认 1；提高并发会增加 API 限流风险。</p>
            </Field>
            <div className="flex items-center justify-between rounded-lg border border-card-border bg-surface p-3">
              <div>
                <label className="text-xs font-bold text-foreground">临界评分二次复核</label>
                <p className="mt-1 text-xs text-muted">默认关闭；开启后会增加 AI 调用次数。</p>
              </div>
              <Switch checked={config.ai?.scoring_second_review ?? false} onChange={v => updateConfig('ai.scoring_second_review', v)} />
            </div>
            {(config.profile?.ai_greeting_enabled ?? true) && <div className="rounded-2xl border border-primary/20 bg-surface-muted p-4">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <label className="text-sm font-black text-foreground">招呼语质量提醒</label>
                  <p className="mt-1 text-xs leading-5 text-muted">可选检查一次，只提供建议，不拒绝或自动改写文案。默认关闭。</p>
                </div>
                <Switch
                  aria-label="招呼语质量提醒"
                  checked={config.ai?.greeting_style_suggestions ?? false}
                  onChange={value => updateConfig('ai.greeting_style_suggestions', value)}
                />
              </div>
            </div>}
            <div className="rounded-2xl border border-card-border bg-surface p-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-sm font-black text-foreground">AI 连接检测</div>
                  <p className="mt-1 text-xs text-muted">{localAi ? '检查本地授权记录和工具是否变更；实际登录及额度在执行时检查。' : '不会消耗对话 Token；检测已保存的 Key、Base URL 和服务可用性。'}</p>
                </div>
                <Button variant="secondary" size="sm" onClick={handleAiTest} disabled={aiTest.testing || localAiBusy}>
                  {aiTest.testing ? '检测中...' : '测试连接'}
                </Button>
              </div>
              {aiTest.message && (
                <p className={`mt-2 rounded-lg px-3 py-2 text-xs ${
                  aiTest.ok ? 'bg-success-soft text-success' : 'bg-danger-soft text-danger'
                }`}>
                  {aiTest.message}
                </p>
              )}
            </div>
          </div>
        </SectionCard>

        {/* Anti-monitoring Section */}
        <SectionCard title="安全设置" sectionKey="collection" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <p className="text-xs leading-6 text-muted">{PLATFORM_SAFETY_NOTICE}</p>
            {DELIVERY_ONLY_PLATFORMS.map(platform => (
              <fieldset key={platform} className="rounded-2xl border border-card-border p-4">
                <legend className="px-2 text-sm font-bold">{PLATFORM_LABELS[platform]}独立安全额度</legend>
                <div className="grid gap-4 md:grid-cols-2">
                  {PLATFORM_SAFETY_FIELDS.map(field => (
                    <Field key={field.key} label={field.label}>
                      <Input
                        aria-label={`${PLATFORM_LABELS[platform]}${field.label}`}
                        type="number" min={1} step={1}
                        value={config.platforms?.[platform]?.safety?.[field.key] ?? field.defaultValue}
                        onChange={event => updateConfig(`platforms.${platform}.safety.${field.key}`, event.target.value === '' ? '' : Number(event.target.value))}
                      />
                    </Field>
                  ))}
                </div>
                {platform === 'zhilian' && (
                  <div className="mt-4">
                    <Field label="智联投递 PDF 文件名">
                      <Input aria-label="智联投递 PDF 文件名" value={config.platforms?.zhilian?.delivery?.resume_name || ''}
                        onChange={event => updateConfig('platforms.zhilian.delivery.resume_name', event.target.value)}
                        placeholder="与智联已有附件的文件名完全一致" />
                    </Field>
                    <p className="mt-1 text-xs text-muted">确认投递后，自动选中这个唯一匹配的 PDF 并提交；文件缺失、重名或出现其他弹窗时暂停。留空则由你手动选择。</p>
                  </div>
                )}
              </fieldset>
            ))}
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="BOSS 单日搜索页上限">
                <Input type="number" value={config.collection?.daily_search_page_limit ?? 60} onChange={e => updateConfig('collection.daily_search_page_limit', Number(e.target.value))} min={1} max={200} />
                {bossTheoreticalPages > 0 && (
                  <p className={`mt-1 text-xs ${bossTheoreticalExceedsLimit ? 'font-bold text-warning' : 'text-muted'}`}>
                    当前搜索组合理论最多 {bossTheoreticalPages} 页；{bossTheoreticalExceedsLimit ? `超过本上限 ${bossDailySearchLimit} 页，会在设置处和执行时提示。` : '未超过本上限。'}
                  </p>
                )}
              </Field>
              <Field label="BOSS 单日详情页尝试上限">
                <Input type="number" value={config.collection?.daily_detail_page_limit ?? 900} onChange={e => updateConfig('collection.daily_detail_page_limit', Number(e.target.value))} min={1} max={1000} />
                <p className="mt-1 text-xs text-muted">只计算打开岗位详情的尝试；列表中跳过的重复、过滤岗位不占用详情额度。详情访问也计入下方总上限。</p>
              </Field>
              <Field label="BOSS 连续页面失败停止阈值">
                <Input type="number" value={config.collection?.max_consecutive_page_failures ?? 3} onChange={e => updateConfig('collection.max_consecutive_page_failures', Number(e.target.value))} min={1} max={10} />
              </Field>
              <NumberRangeField
                label="BOSS 风险暂停范围（分钟）"
                minValue={config.collection?.risk_pause_min_minutes ?? 5}
                maxValue={config.collection?.risk_pause_max_minutes ?? 10}
                onMinChange={value => updateConfig('collection.risk_pause_min_minutes', value)}
                onMaxChange={value => updateConfig('collection.risk_pause_max_minutes', value)}
                min={1}
                max={60}
              />
              <Field label="BOSS 操作间隔倍率">
                <Input type="number" value={config.collection?.collection_delay_multiplier ?? 1.5} onChange={e => updateConfig('collection.collection_delay_multiplier', Number(e.target.value))} min={1} max={5} step={0.1} />
                <p className="mt-1 text-xs text-muted">同时作用于 BOSS 采集和监测的页面操作与每轮等待；数值越大，间隔越长。</p>
              </Field>
              <NumberRangeField
                label="BOSS 采集后投递冷却范围（分钟）"
                minValue={config.collection?.delivery_cooldown_min_minutes ?? 5}
                maxValue={config.collection?.delivery_cooldown_max_minutes ?? 15}
                onMinChange={value => updateConfig('collection.delivery_cooldown_min_minutes', value)}
                onMaxChange={value => updateConfig('collection.delivery_cooldown_max_minutes', value)}
                min={0}
                max={240}
              />
            </div>
            <p className="text-xs text-muted">完成 BOSS 采集后，每次会在设定区间内随机等待一次再投递；默认为 5–15 分钟，单独采集不受影响。</p>
            <Field label="BOSS 单日页面访问总上限">
              <Input type="number" value={config.safety?.daily_platform_page_limit ?? 1100} onChange={e => updateConfig('safety.daily_platform_page_limit', Number(e.target.value))} min={1} max={2000} />
              <p className="mt-1 text-xs text-muted">合计 BOSS 搜索页、详情页、自动投递和监测打开的页面；默认 1100 次，可容纳 60 次搜索与 900 次详情，另余 140 次供其他操作使用。其他平台不占用。</p>
            </Field>
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="每日发送上限">
                <Input type="number" value={config.throttle?.daily_limit || 30} onChange={e => updateConfig('throttle.daily_limit', Number(e.target.value))} />
              </Field>
              <NumberRangeField
                label="发送间隔范围（秒）"
                minValue={config.throttle?.interval_min ?? 60}
                maxValue={config.throttle?.interval_max ?? 180}
                onMinChange={value => updateConfig('throttle.interval_min', value)}
                onMaxChange={value => updateConfig('throttle.interval_max', value)}
                min={10}
                max={600}
              />
            </div>
            <div className="grid items-end gap-4 md:grid-cols-2">
              <div className="flex h-9 items-center justify-between rounded-md border border-card-border bg-surface px-3">
                <label className="text-xs text-foreground">发送前模拟浏览</label>
                <Switch checked={config.throttle?.browse_before_greet ?? true} onChange={v => updateConfig('throttle.browse_before_greet', v)} />
              </div>
              <NumberRangeField
                label="模拟浏览时长范围（秒）"
                minValue={config.throttle?.browse_duration_min ?? 15}
                maxValue={config.throttle?.browse_duration_max ?? 30}
                onMinChange={value => updateConfig('throttle.browse_duration_min', value)}
                onMaxChange={value => updateConfig('throttle.browse_duration_max', value)}
                min={5}
                max={120}
                disabled={!(config.throttle?.browse_before_greet ?? true)}
              />
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="发送时间窗口">
                <SendWindowsInput value={config.throttle?.send_windows ?? ['09:00-16:00']} onChange={v => updateConfig('throttle.send_windows', v)} />
                <p className="mt-1 text-xs text-muted">当天最后一个窗口结束时自动停止。</p>
              </Field>
              <Field label="随机休息概率">
                <Input type="number" value={config.throttle?.day_off_probability || 0.05} onChange={e => updateConfig('throttle.day_off_probability', Number(e.target.value))} step={0.01} min={0} max={1} />
              </Field>
            </div>
          </div>
        </SectionCard>

        {/* Monitor Section */}
        <SectionCard title="监控设置" sectionKey="monitor" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <Field label="检查间隔 (分钟)">
              <Input type="number" value={config.monitor?.interval || 30} onChange={e => updateConfig('monitor.interval', Number(e.target.value))} min={1} max={120} />
              <p className="mt-1 text-xs text-muted">单独监测会立即检查一次；后续轮询还会乘以 BOSS 操作间隔倍率。</p>
            </Field>
            <Field label="全流程首次监测冷却 (分钟)">
              <Input type="number" value={config.monitor?.initial_cooldown_minutes ?? 10} onChange={e => updateConfig('monitor.initial_cooldown_minutes', Number(e.target.value))} min={0} max={120} />
              <p className="mt-1 text-xs text-muted">仅运行全流程发送结束后生效；单独监测立即检查，停止任务可取消等待。</p>
            </Field>
            <Field label="聊天页 URL">
              <Input value={config.monitor?.chat_url || ''} onChange={e => updateConfig('monitor.chat_url', e.target.value)} />
            </Field>
            <Field label="每轮最多处理对话数">
              <Input type="number" value={config.monitor?.max_conversations_per_cycle ?? 5} onChange={e => updateConfig('monitor.max_conversations_per_cycle', Number(e.target.value))} min={1} max={20} />
            </Field>
            <Field label="连续页面失败停止阈值">
              <Input type="number" value={config.monitor?.max_consecutive_page_failures ?? 3} onChange={e => updateConfig('monitor.max_consecutive_page_failures', Number(e.target.value))} min={1} max={10} />
            </Field>
            <Field label="每轮最多发简历数">
              <Input type="number" value={config.monitor?.max_resume_sends_per_cycle || 5} onChange={e => updateConfig('monitor.max_resume_sends_per_cycle', Number(e.target.value))} min={1} />
            </Field>
            <div className="flex items-center justify-between rounded-2xl border border-card-border bg-surface p-4">
              <div>
                <label className="text-sm font-black text-foreground">检测到 HR 问题时自动回复</label>
                <p className="mt-1 text-xs text-muted">默认关闭。关闭时只生成回复建议，需要你在“监测执行”中确认后发送。</p>
              </div>
              <Switch checked={config.monitor?.auto_reply_hr_questions ?? false} onChange={v => updateConfig('monitor.auto_reply_hr_questions', v)} />
            </div>
          </div>
        </SectionCard>

        {/* Follow-up Section */}
        <SectionCard title="跟进设置" sectionKey="follow_up" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <label className="text-xs text-foreground">启用自动跟进</label>
              <Switch checked={config.follow_up?.enabled ?? false} onChange={v => updateConfig('follow_up.enabled', v)} />
            </div>
            <Field label="跟进间隔 (小时)">
              <Input type="number" value={config.follow_up?.interval_hours || 48} onChange={e => updateConfig('follow_up.interval_hours', Number(e.target.value))} min={12} max={168} />
            </Field>
            <div className="flex items-center justify-between">
              <label className="text-xs text-foreground">跳过周末节假日</label>
              <Switch checked={config.follow_up?.skip_weekends ?? true} onChange={v => updateConfig('follow_up.skip_weekends', v)} />
            </div>
          </div>
        </SectionCard>

        {/* Dedup Section */}
        <SectionCard title="去重设置" sectionKey="dedup" expanded={expandedSections} toggle={toggleSection}>
          <div className="space-y-4">
            <Field label="历史记录文件路径">
              <Input value={config.dedup?.history_file || ''} onChange={e => updateConfig('dedup.history_file', e.target.value)} />
            </Field>
          </div>
        </SectionCard>
    </fieldset>
  )
}

// Helper components
function SectionCard({ title, sectionKey, expanded, toggle, children }: {
  title: string; sectionKey: string; expanded: Record<string, boolean>; toggle: (k: string) => void; children: React.ReactNode
}) {
  const isExpanded = expanded[sectionKey] ?? false
  return (
    <Card>
      <button
        data-tour={sectionKey === 'ai' ? 'ai-section' : undefined}
        className="w-full flex items-center justify-between p-4 transition-colors hover:bg-surface"
        onClick={() => toggle(sectionKey)}
      >
        <span className="text-sm font-black text-foreground">{title}</span>
        {isExpanded ? <ChevronDown className="w-4 h-4 text-foreground" /> : <ChevronRight className="w-4 h-4 text-foreground" />}
      </button>
      {isExpanded && <div className="px-4 pb-4">{children}</div>}
    </Card>
  )
}

function Field({ label, children, hint, dataTour }: { label: string; children: React.ReactNode; hint?: string; dataTour?: string }) {
  return (
    <div data-tour={dataTour}>
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label className="block text-xs text-foreground">{label}</label>
        {hint && <span className="text-[11px] leading-4 text-muted">{hint}</span>}
      </div>
      {children}
    </div>
  )
}

function NumberRangeField({
  label,
  minValue,
  maxValue,
  onMinChange,
  onMaxChange,
  min,
  max,
  step,
  disabled = false,
}: {
  label: string
  minValue: number
  maxValue: number
  onMinChange: (value: number) => void
  onMaxChange: (value: number) => void
  min?: number
  max?: number
  step?: number
  disabled?: boolean
}) {
  const inputClassName = 'h-9 min-w-0 flex-1 bg-transparent px-2 text-center text-sm text-foreground outline-none disabled:cursor-not-allowed disabled:text-muted'

  return (
    <Field label={label}>
      <div className="flex h-9 items-center overflow-hidden rounded-md border border-card-border bg-card focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/30">
        <span className="shrink-0 pl-3 text-[11px] text-muted">最少</span>
        <input
          aria-label={`${label}最少`}
          className={inputClassName}
          type="number"
          value={minValue}
          onChange={event => onMinChange(Number(event.target.value))}
          min={min}
          max={max}
          step={step}
          disabled={disabled}
        />
        <span className="flex h-full shrink-0 items-center border-x border-card-border bg-surface px-3 text-xs font-bold text-muted">至</span>
        <span className="shrink-0 pl-3 text-[11px] text-muted">最多</span>
        <input
          aria-label={`${label}最多`}
          className={inputClassName}
          type="number"
          value={maxValue}
          onChange={event => onMaxChange(Number(event.target.value))}
          min={min}
          max={max}
          step={step}
          disabled={disabled}
        />
      </div>
    </Field>
  )
}
