export const PLATFORM_IDS = ['boss', 'zhilian', '51job', 'liepin', 'yupao', 'shixiseng'] as const
export type PlatformId = typeof PLATFORM_IDS[number]

export function isPlatformId(value: unknown): value is PlatformId {
  return PLATFORM_IDS.some(id => id === value)
}

export const YUPAO_PAGE_LIMIT_HINT = '每组城市和关键词仅采集公开首屏。'

export const EXTERNAL_PLATFORMS = PLATFORM_IDS.filter(id => id !== 'boss')

export const PLATFORM_LABELS: Record<string, string> = {
  boss: 'BOSS 直聘', zhilian: '智联招聘', '51job': '前程无忧',
  liepin: '猎聘', yupao: '鱼泡直聘', shixiseng: '实习僧',
}

export const PLATFORM_SHORT_LABELS: Record<string, string> = {
  ...PLATFORM_LABELS, boss: 'BOSS', zhilian: '智联', '51job': '51job', yupao: '鱼泡',
}

const domains: Record<PlatformId, string> = {
  boss: 'zhipin.com', zhilian: 'zhaopin.com', '51job': '51job.com',
  liepin: 'liepin.com', yupao: 'yupao.com', shixiseng: 'shixiseng.com',
}

export function isExternalPlatform(value: unknown): value is Exclude<PlatformId, 'boss'> {
  return isPlatformId(value) && value !== 'boss'
}

export function safeJobUrl(value: string | undefined | null, platform: string): string {
  if (!value || !isPlatformId(platform)) return ''
  if (platform === 'shixiseng') return /^https:\/\/www\.shixiseng\.com\/intern\/inn_[A-Za-z0-9]+$/.test(value) ? value : ''
  try {
    const url = platform === 'boss' ? new URL(value, 'https://www.zhipin.com') : new URL(value)
    const domain = domains[platform]
    if (url.protocol !== 'https:' || url.username || url.password) return ''
    return url.hostname === domain || url.hostname.endsWith(`.${domain}`) ? url.href : ''
  } catch {
    return ''
  }
}
