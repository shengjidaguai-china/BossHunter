import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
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
