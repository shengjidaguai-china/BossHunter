import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { ResumeUploadSection } from './ResumeUploadSection'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('clears stale resume card when a subsequent load returns an error', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ filename: 'old.md', path: '/old.md', size: 10, content: '# Old' }), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ error: '配置的简历文件不存在或无法读取' }), { status: 404 }))
  vi.stubGlobal('fetch', fetchMock)

  const updateConfig = vi.fn()
  const { rerender } = render(<ResumeUploadSection currentResumePath="/old.md" updateConfig={updateConfig} />)
  await screen.findByText('old.md')

  rerender(<ResumeUploadSection currentResumePath="/missing.md" updateConfig={updateConfig} />)
  await screen.findByText('配置的简历文件不存在或无法读取')
  await waitFor(() => expect(screen.queryByText('old.md')).toBeNull())
})

it('reports generic upload failure instead of network error on non-JSON 502 response', async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).includes('/upload')) {
      return new Response('<html>502 Bad Gateway</html>', { status: 502 })
    }
    return new Response('', { status: 200 })
  })
  vi.stubGlobal('fetch', fetchMock)

  const { container } = render(<ResumeUploadSection currentResumePath="" updateConfig={vi.fn()} />)
  const input = container.querySelector('input[type="file"]') as HTMLInputElement
  const file = new File(['# resume'], 'resume.md', { type: 'text/markdown' })
  fireEvent.change(input, { target: { files: [file] } })

  await screen.findByText('简历上传失败')
  expect(screen.queryByText('网络错误，简历上传失败')).toBeNull()
})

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
