import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ResumeUploadSection } from './ResumeUploadSection'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('keeps drop highlight active when dragleave moves to a child node', () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 200 })))
  render(<ResumeUploadSection currentResumePath="" updateConfig={vi.fn()} />)
  const label = screen.getByText(/拖拽或点击上传/).closest('label')!
  const child = label.firstElementChild!

  fireEvent.dragOver(label)
  expect(label.className).toContain('border-primary bg-surface')

  const leaveToChild = new MouseEvent('dragleave', { bubbles: true, cancelable: true, relatedTarget: child })
  fireEvent(label, leaveToChild)
  expect(label.className).toContain('border-primary bg-surface')

  const leaveOutside = new MouseEvent('dragleave', { bubbles: true, cancelable: true, relatedTarget: document.body })
  fireEvent(label, leaveOutside)
  expect(label.className).toContain('border-card-border')
})
