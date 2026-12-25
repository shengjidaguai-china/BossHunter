import { describe, expect, it } from 'vitest'
import { ACTION_LABELS, getActionLabel } from './status'

/**
 * Actions actually written to the history table by the backend
 * (db.py, greeter.py, scorer.py, monitor.py, sender.py, ui/confirm.py,
 * web/server.py). A missing entry makes dashboards show raw codes.
 */
const BACKEND_HISTORY_ACTIONS = [
  'agent_evaluated',
  'approved',
  'auto_replied',
  'error',
  'greeting_edited',
  'greeting_failed',
  'greeting_selected',
  'hr_reply_detected',
  'manual_sent',
  'needs_resume',
  'outreach_resume_edited',
  'outreach_resume_reviewed',
  'rejected',
  'reply_dismissed',
  'reply_pending',
  'replied',
  'restored',
  'resume_failed',
  'resume_failed_dismissed',
  'resume_sent',
  'score_failed',
  'sent',
  'skipped',
  'soft_deleted',
  'status_changed',
  'follow_up_sent',
]

describe('ACTION_LABELS', () => {
  it.each(BACKEND_HISTORY_ACTIONS)('labels backend action %j in Chinese', action => {
    const label = ACTION_LABELS[action]
    expect(label, `missing label for ${action}`).toBeTruthy()
    // Chinese label, not the raw code leaking through.
    expect(label).not.toBe(action)
    expect(label).toMatch(/[一-鿿]/)
  })

  it('keeps getActionLabel fallbacks for unknown or empty actions', () => {
    expect(getActionLabel('some_future_action')).toBe('some_future_action')
    expect(getActionLabel('')).toBe('未知')
    expect(getActionLabel(null)).toBe('未知')
    expect(getActionLabel(undefined)).toBe('未知')
  })
})
