import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { useState } from 'react'
import { OnboardingTour } from './OnboardingTour'

function SaveControl() {
  const [dirty, setDirty] = useState(true)
  return <button data-tour="config-save" disabled={!dirty} onClick={() => setDirty(false)}>保存</button>
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    disconnect() {}
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('walks from the highlighted config entry to the real form controls', async () => {
  render(
    <MemoryRouter initialEntries={['/']}>
      <Link to="/" data-tour="nav-workbench">工作台</Link>
      <Link to="/config" data-tour="nav-config">配置</Link>
      <Routes>
        <Route path="/" element={<>
          <a data-tour="chrome-guide" href="/chrome-help">连接 Chrome</a>
          <button data-tour="check-preflight">检查准备情况</button>
        </>} />
        <Route path="/config" element={<>
          <div data-tour="resume-upload">简历上传区域</div>
          <div data-tour="search-keywords">搜索关键词</div>
          <div data-tour="search-city">选择城市</div>
          <button data-tour="ai-section">AI 设置</button>
          <div data-tour="ai-fields">模型与 API Key</div>
          <SaveControl />
        </>} />
      </Routes>
      <OnboardingTour />
    </MemoryRouter>,
  )

  act(() => window.dispatchEvent(new Event('bosshunter:start-onboarding')))
  expect((await screen.findByRole('dialog', { name: '交互引导' })).textContent).toContain('点击左侧“配置”')
  fireEvent.click(screen.getByRole('link', { name: '配置' }))
  expect((await screen.findByRole('dialog', { name: '交互引导' })).textContent).toContain('上传简历')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('搜索关键词')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('搜索城市')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('点击“AI 设置”')
  fireEvent.click(screen.getByRole('button', { name: 'AI 设置' }))
  expect((await screen.findByRole('dialog', { name: '交互引导' })).textContent).toContain('模型')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('保存')
  expect((screen.getByRole('button', { name: '下一步' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '保存' }))
  await waitFor(() => expect((screen.getByRole('button', { name: '下一步' }) as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('工作台')
  fireEvent.click(screen.getByRole('link', { name: '工作台' }))
  expect((await screen.findByRole('dialog', { name: '交互引导' })).textContent).toContain('连接 Chrome')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('检查准备情况')
  fireEvent.click(screen.getByRole('button', { name: '检查准备情况' }))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '交互引导' })).toBeNull())
})

function CollapsibleAiSection() {
  const [open, setOpen] = useState(true)
  return <>
    <button data-tour="ai-section" onClick={() => setOpen(value => !value)}>AI 设置</button>
    {open && <div data-tour="ai-fields">模型与 API Key</div>}
  </>
}

it('recovers when a click advance unmounts the next step target on the same route', async () => {
  render(
    <MemoryRouter initialEntries={['/']}>
      <Link to="/config" data-tour="nav-config">配置</Link>
      <Routes>
        <Route path="/" element={<div />} />
        <Route path="/config" element={<>
          <div data-tour="resume-upload">简历上传区域</div>
          <div data-tour="search-keywords">搜索关键词</div>
          <div data-tour="search-city">选择城市</div>
          <CollapsibleAiSection />
          <SaveControl />
        </>} />
      </Routes>
      <OnboardingTour />
    </MemoryRouter>,
  )

  act(() => window.dispatchEvent(new Event('bosshunter:start-onboarding')))
  await screen.findByRole('dialog', { name: '交互引导' })
  fireEvent.click(screen.getByRole('link', { name: '配置' }))
  await screen.findByText('简历上传区域')
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('点击“AI 设置”')

  // The section starts expanded (user opened it earlier); clicking the header
  // collapses it while the tour advances to the ai-fields step.
  fireEvent.click(screen.getByRole('button', { name: 'AI 设置' }))
  const dialog = await screen.findByRole('dialog', { name: '交互引导' })
  expect(dialog.textContent).toContain('连接 AI')
  // Same route but target hidden: must NOT claim "not on this page" or show a
  // navigate button that would be a no-op.
  expect(dialog.textContent).toContain('目标区域当前未显示')
  expect(dialog.textContent).not.toContain('当前步骤不在此页')
  expect(screen.queryByRole('button', { name: '前往当前步骤' })).toBeNull()

  // Re-open the section; the tour must relocate without a route change.
  fireEvent.click(screen.getByRole('button', { name: 'AI 设置' }))
  await waitFor(() => expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).not.toContain('目标区域当前未显示'))
  expect(screen.getByRole('dialog', { name: '交互引导' }).textContent).toContain('连接 AI')
})

it('keeps the navigate prompt only when the step belongs to another route', async () => {
  render(
    <MemoryRouter initialEntries={['/config']}>
      <Link to="/" data-tour="nav-workbench">工作台</Link>
      <Routes>
        <Route path="/" element={<div />} />
        <Route path="/config" element={<div />} />
      </Routes>
      <OnboardingTour />
    </MemoryRouter>,
  )

  act(() => window.dispatchEvent(new Event('bosshunter:start-onboarding')))
  const dialog = await screen.findByRole('dialog', { name: '交互引导' })
  expect(dialog.textContent).toContain('当前步骤不在此页')
  expect(screen.getByRole('button', { name: '前往当前步骤' })).toBeTruthy()
})
