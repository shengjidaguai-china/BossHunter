import { expect, it } from 'vitest'
import { resumeOriginalPreviewSrc } from './resumeDisplay'

it('appends cache buster cleanly when preview URL already has query or hash', () => {
  expect(resumeOriginalPreviewSrc({ original_preview_url: '/api/resume/original?v=2', cache_buster: '123' })).toBe(
    '/api/resume/original?v=2&t=123',
  )
  expect(resumeOriginalPreviewSrc({ original_preview_url: '/api/resume/original#page=1', cache_buster: '123' })).toBe(
    '/api/resume/original?t=123#page=1',
  )
  expect(resumeOriginalPreviewSrc({ original_preview_url: '/api/resume/original?v=2#page=1', cache_buster: '123' })).toBe(
    '/api/resume/original?v=2&t=123#page=1',
  )
})
