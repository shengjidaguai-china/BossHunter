import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ResumeUploadSection } from './ResumeUploadSection'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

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
