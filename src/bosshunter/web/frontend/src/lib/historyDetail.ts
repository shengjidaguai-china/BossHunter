import type { HistoryItem } from '@/hooks/useDashboard'

export interface ParsedHistoryDetail {
  schema: string
  hrQuestion: string
  aiReply: string
  systemReason: string
  pendingHistoryId: number | null
  conversationTail: Array<{ sender: string; text: string; time?: string; kind?: string }>
}

type PayloadSource = Record<string, unknown>

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

/**
 * Normalize one parsed payload into ParsedHistoryDetail. Server-exposed
 * detail_payload and JSON.parse results are untyped at runtime (hand-edited
 * rows, legacy data, future producers), so every field is guarded here —
 * the previous guards only existed in the JSON.parse branch, which is dead
 * code whenever detail_payload is present.
 */
function normalizePayload(payload: PayloadSource, action: string): ParsedHistoryDetail {
  const payloadReply = text(payload.ai_reply) || text(payload.manual_reply)
  const systemReason = text(payload.system_reason)
  return {
    schema: text(payload.schema) || 'unknown',
    hrQuestion: text(payload.hr_question) || text(payload.pending_hr_question),
    aiReply: action === 'resume_failed' ? '' : payloadReply,
    systemReason: systemReason || (action === 'resume_failed' ? payloadReply : ''),
    pendingHistoryId: typeof payload.pending_history_id === 'number' ? payload.pending_history_id : null,
    conversationTail: Array.isArray(payload.conversation_tail)
      ? payload.conversation_tail as ParsedHistoryDetail['conversationTail']
      : [],
  }
}

export function parseHistoryDetail(item: HistoryItem): ParsedHistoryDetail {
  if (item.detail_payload) {
    return normalizePayload(item.detail_payload as unknown as PayloadSource, item.action)
  }

  if (!item.detail) {
    return {
      schema: 'legacy_text',
      hrQuestion: '',
      aiReply: '',
      systemReason: '',
      pendingHistoryId: null,
      conversationTail: [],
    }
  }

  try {
    const parsed = JSON.parse(item.detail)
    if (parsed && typeof parsed === 'object') {
      return normalizePayload(parsed as PayloadSource, item.action)
    }
  } catch {
    // Legacy text detail.
  }

  return {
    schema: 'legacy_text',
    hrQuestion: '',
    aiReply: item.action === 'resume_failed' ? '' : item.detail,
    systemReason: item.action === 'resume_failed' ? item.detail : '',
    pendingHistoryId: null,
    conversationTail: [],
  }
}
