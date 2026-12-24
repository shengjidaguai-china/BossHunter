import { describe, expect, it } from 'vitest'
import { classifyHrActive, EMPTY_JOB_FILTERS, filterJobs, hasActiveJobFilters, parseMonthlySalaryK, type JobFilters } from './jobFilters'
import type { Job } from '@/hooks/useDashboard'

function job(overrides: Partial<Job>): Job {
  return {
    id: 'job', source_platform: 'boss', title: '岗位', company: '公司', salary: '10K', city: '北京', experience: '',
    education: '本科', recruitment_type: 'experienced', jd: '', score: 80, score_reason: '', greeting: '', status: 'ready',
    hr_name: '', hr_title: '', hr_active: '', company_size: '', company_industry: '', url: '', created_at: '', ...overrides,
  }
}

describe('job multi-select filters', () => {
  it('matches any selected value within a field', () => {
    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, sourcePlatform: ['boss', 'zhilian'], status: ['ready', 'filtered'] }
    expect(filterJobs([
      job({ id: 'boss-ready' }),
      job({ id: 'zhilian-filtered', source_platform: 'zhilian', status: 'filtered' }),
      job({ id: 'liepin-ready', source_platform: 'liepin' }),
    ], filters).map(item => item.id)).toEqual(['boss-ready', 'zhilian-filtered'])
  })

  it('treats unknown education as an option alongside recognized values', () => {
    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, education: ['硕士', 'unknown'] }
    expect(filterJobs([job({ id: 'master', education: '硕士' }), job({ id: 'unknown', education: '' }), job({ id: 'bachelor' })], filters).map(item => item.id)).toEqual(['master', 'unknown'])
  })

  it('matches any selected city, including district-suffixed labels', () => {
    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, city: ['北京', '上海'] }
    expect(filterJobs([
      job({ id: 'beijing' }),
      job({ id: 'shanghai-pudong', city: '上海·浦东新区' }),
      job({ id: 'shenzhen', city: '深圳' }),
    ], filters).map(item => item.id)).toEqual(['beijing', 'shanghai-pudong'])
  })

  it('treats space-only education as unknown like server search', () => {
    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, education: ['unknown'] }
    expect(filterJobs([
      job({ id: 'spaces', education: '   ' }),
      job({ id: 'bachelor' }),
    ], filters).map(item => item.id)).toEqual(['spaces'])
  })

  it('does not count empty multi-selects as active filters', () => {
    expect(hasActiveJobFilters(EMPTY_JOB_FILTERS)).toBe(false)
    expect(hasActiveJobFilters({ ...EMPTY_JOB_FILTERS, status: ['ready'] })).toBe(true)
  })

  it('classifies and filters recruiter activity tiers', () => {
    expect(classifyHrActive('在线')).toBe('online')
    expect(classifyHrActive('刚刚KANZHUN活跃')).toBe('just_now')
    expect(classifyHrActive('2直聘月内活跃')).toBe('older')
    expect(classifyHrActive('近半年活跃')).toBe('older')
    expect(classifyHrActive('刚刚活跃')).toBe('just_now')
    expect(classifyHrActive('今日活跃')).toBe('today')
    expect(classifyHrActive('3日内活跃')).toBe('week')
    expect(classifyHrActive('2周内活跃')).toBe('month')
    expect(classifyHrActive('半年前活跃')).toBe('older')
    expect(classifyHrActive('')).toBe('unknown')

    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, hrActive: ['online', 'week', 'unknown'] }
    expect(filterJobs([
      job({ id: 'online', hr_active: '在线' }),
      job({ id: 'week', hr_active: '3日内活跃' }),
      job({ id: 'month', hr_active: '2周内活跃' }),
      job({ id: 'old', hr_active: '半年前活跃' }),
      job({ id: 'unknown', hr_active: '' }),
    ], filters).map(item => item.id)).toEqual(['online', 'week', 'unknown'])
  })
})

describe('multi-platform monthly salary parsing and filtering', () => {
  it('parses K, 元, 千, 万, W, and annualized salaries consistently with backend', () => {
    expect(parseMonthlySalaryK('10-15K')).toEqual([10, 15])
    expect(parseMonthlySalaryK('15-10K')).toEqual([10, 15])
    expect(parseMonthlySalaryK('12K以上')).toEqual([12, 12])
    expect(parseMonthlySalaryK('8000-15000元')).toEqual([8, 15])
    expect(parseMonthlySalaryK('8000元-1.2万')).toEqual([8, 12])
    expect(parseMonthlySalaryK('1万-15000元')).toEqual([10, 15])
    expect(parseMonthlySalaryK('1.5-2万/月')).toEqual([15, 20])
    expect(parseMonthlySalaryK('1.5万至2万/月')).toEqual([15, 20])
    expect(parseMonthlySalaryK('8千-1.2万')).toEqual([8, 12])
    expect(parseMonthlySalaryK('5-8千元')).toEqual([5, 8])
    expect(parseMonthlySalaryK('1.5w-2.5w')).toEqual([15, 25])
    expect(parseMonthlySalaryK('15000元')).toEqual([15, 15])
    expect(parseMonthlySalaryK('1.5万/月')).toEqual([15, 15])
    expect(parseMonthlySalaryK('24-30万/年')).toEqual([20, 25])
    expect(parseMonthlySalaryK('24-30万／年')).toEqual([20, 25])
    expect(parseMonthlySalaryK('年薪30万')).toEqual([25, 25])
    expect(parseMonthlySalaryK('240-360K/年')).toEqual([20, 30])
  })

  it('rejects daily, weekly, hourly, and ambiguous salary strings', () => {
    for (const value of [
      '1.5k/天',
      '1-2K/天',
      '150-200元/天',
      '200-300元／天',
      '50-80元/小时',
      '30元每小时',
      '时薪30元',
      '1000-1500元/周',
      '日结200元',
      '15-25',
      '12KB',
      '5-10word',
      '0元',
      '薪资面议',
      '',
    ]) {
      expect(parseMonthlySalaryK(value), value).toBeNull()
    }
  })

  it('filters multi-platform jobs by monthly salary range and excludes daily rates', () => {
    const filters: JobFilters = { ...EMPTY_JOB_FILTERS, salaryMin: '10', salaryMax: '18' }
    const jobs = [
      job({ id: 'boss-k', source_platform: 'boss', salary: '12-18K' }),
      job({ id: 'zhilian-yuan', source_platform: 'zhilian', salary: '8000-15000元' }),
      job({ id: 'job51-qian-wan', source_platform: '51job', salary: '8千-1.2万' }),
      job({ id: 'job51-annual', source_platform: '51job', salary: '24-30万/年' }),
      job({ id: 'yupao-wan', source_platform: 'yupao', salary: '1.5-2万/月' }),
      job({ id: 'daily-k', source_platform: 'boss', salary: '1.5k/天' }),
      job({ id: 'daily-yuan', source_platform: 'zhilian', salary: '200-300元/天' }),
      job({ id: 'too-low', source_platform: 'zhilian', salary: '5000-7000元' }),
    ]
    expect(filterJobs(jobs, filters).map(item => item.id)).toEqual([
      'boss-k',
      'zhilian-yuan',
      'job51-qian-wan',
      'yupao-wan',
    ])
  })
})
