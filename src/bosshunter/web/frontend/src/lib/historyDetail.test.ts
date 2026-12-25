import { describe, expect, it } from 'vitest'
import { parseHistoryDetail } from './historyDetail'
import type { HistoryItem } from '@/hooks/useDashboard'

function item(overrides: Partial<HistoryItem>): HistoryItem {
  return {
    id: 1,
    job_id: 'job-1',
    action: 'replied',
    detail: '',
    created_at: '2026-12-25 08:00:00',
    company: '示例公司',
    title: '示例岗位',
    ...overrides,
  } as HistoryItem
}

describe('parseHistoryDetail payload guards', () => {
  it('drops a non-array conversation_tail instead of crashing the panel', () => {
    // Hand-edited rows / legacy producers can put a string or object here;
    // DashboardPage calls conversationTail.forEach on the result.
    const parsed = parseHistoryDetail(item({
      detail_payload: { schema: 'replied.v1', conversation_tail: 'oops' } as never,
    }))
    expect(parsed.conversationTail).toEqual([])
    expect(() => parsed.conversationTail.forEach(() => {})).not.toThrow()
  })

  it('normalizes non-string reply and question fields to empty strings', () => {
    const parsed = parseHistoryDetail(item({
      detail_payload: {
        schema: 'replied.v1',
        ai_reply: 42,
        hr_question: { nested: true },
        system_reason: null,
        pending_history_id: 'not-a-number',
      } as never,
    }))
    expect(parsed.aiReply).toBe('')
    expect(parsed.hrQuestion).toBe('')
    expect(parsed.systemReason).toBe('')
    expect(parsed.pendingHistoryId).toBeNull()
    expect(parsed.schema).toBe('replied.v1')
  })

  it('keeps the valid payload path working unchanged', () => {
    const parsed = parseHistoryDetail(item({
      detail_payload: {
        schema: 'replied.v1',
        hr_question: '在吗',
        ai_reply: '在的',
        pending_history_id: 7,
        conversation_tail: [{ sender: 'hr', text: '在吗' }],
      },
    }))
    expect(parsed).toEqual({
      schema: 'replied.v1',
      hrQuestion: '在吗',
      aiReply: '在的',
      systemReason: '',
      pendingHistoryId: 7,
      conversationTail: [{ sender: 'hr', text: '在吗' }],
    })
  })

  it('applies the same guards to the JSON.parse fallback branch', () => {
    const parsed = parseHistoryDetail(item({
      detail: JSON.stringify({ schema: 'replied.v1', conversation_tail: 'oops', ai_reply: 42 }),
    }))
    expect(parsed.conversationTail).toEqual([])
    expect(parsed.aiReply).toBe('')
  })

  it('keeps resume_failed routing: reply becomes the system reason', () => {
    const parsed = parseHistoryDetail(item({
      action: 'resume_failed',
      detail_payload: { schema: 'resume_failed.v2', ai_reply: '生成失败原因' } as never,
    }))
    expect(parsed.aiReply).toBe('')
    expect(parsed.systemReason).toBe('生成失败原因')

    const legacy = parseHistoryDetail(item({ action: 'resume_failed', detail: '旧版原因' }))
    expect(legacy.aiReply).toBe('')
    expect(legacy.systemReason).toBe('旧版原因')
    expect(legacy.schema).toBe('legacy_text')
  })

  it('falls back to legacy_text for plain text and empty detail', () => {
    expect(parseHistoryDetail(item({ detail: '纯文本' })).aiReply).toBe('纯文本')
    const empty = parseHistoryDetail(item({ detail: '' }))
    expect(empty.schema).toBe('legacy_text')
    expect(empty.conversationTail).toEqual([])
  })
})
