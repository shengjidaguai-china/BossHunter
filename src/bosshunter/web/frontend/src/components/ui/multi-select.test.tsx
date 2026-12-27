import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MultiSelect } from './multi-select'

const options = [
  { value: 'ready', label: '待确认' },
  { value: 'filtered', label: '已过滤' },
  { value: 'skipped', label: '已跳过' },
]

describe('MultiSelect', () => {
  afterEach(cleanup)

  it('shows selected labels instead of only a count', () => {
    render(<MultiSelect value={['ready', 'filtered']} options={options} placeholder="全部状态" onChange={vi.fn()} />)

    expect(screen.getByText('待确认、已过滤')).toBeTruthy()
  })

  it('keeps selected values visible and clearable when missing from options', () => {
    const onChange = vi.fn()
    render(<MultiSelect value={['杭州']} options={[{ value: '北京', label: '北京' }]} placeholder="城市：全部" onChange={onChange} />)

    expect(screen.getByText('杭州')).toBeTruthy()
    fireEvent.click(screen.getByText('杭州').closest('summary')!)
    fireEvent.click(screen.getByRole('button', { name: '清空' }))
    expect(onChange).toHaveBeenCalledWith([])
  })

  it('supports select-all and clear actions', () => {
    const onChange = vi.fn()
    render(<MultiSelect value={['ready']} options={options} placeholder="全部状态" onChange={onChange} />)

    fireEvent.click(screen.getByRole('checkbox', { name: '全选' }))
    expect(onChange).toHaveBeenCalledWith(['ready', 'filtered', 'skipped'])
    fireEvent.click(screen.getByRole('button', { name: '清空' }))
    expect(onChange).toHaveBeenLastCalledWith([])
  })

  it('closes an open filter with Escape and returns focus to its trigger', () => {
    render(<MultiSelect value={[]} options={options} placeholder="全部状态" onChange={vi.fn()} />)
    const trigger = screen.getByText('全部状态').closest('summary')!
    const details = trigger.closest('details')!

    fireEvent.click(trigger)
    expect(details.open).toBe(true)

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(details.open).toBe(false)
    expect(document.activeElement).toBe(trigger)
  })

  it('stops Escape propagation so parent listeners do not also close', () => {
    const onWindowEscape = vi.fn()
    window.addEventListener('keydown', onWindowEscape)
    try {
      render(<MultiSelect value={[]} options={options} placeholder="全部状态" onChange={vi.fn()} />)
      fireEvent.click(screen.getByText('全部状态').closest('summary')!)
      fireEvent.keyDown(document, { key: 'Escape' })
      expect(onWindowEscape).not.toHaveBeenCalled()
    } finally {
      window.removeEventListener('keydown', onWindowEscape)
    }
  })

  it('closes an open filter when clicking outside', () => {
    render(<><MultiSelect value={[]} options={options} placeholder="全部状态" onChange={vi.fn()} /><button>外部区域</button></>)
    const trigger = screen.getByText('全部状态').closest('summary')!
    const details = trigger.closest('details')!

    fireEvent.click(trigger)
    expect(details.open).toBe(true)

    fireEvent.pointerDown(screen.getByRole('button', { name: '外部区域' }))
    expect(details.open).toBe(false)
  })

  it('closes an open filter when keyboard focus moves outside', () => {
    render(<><MultiSelect value={[]} options={options} placeholder="全部状态" onChange={vi.fn()} /><button>下一控件</button></>)
    const trigger = screen.getByText('全部状态').closest('summary')!
    const details = trigger.closest('details')!

    fireEvent.click(trigger)
    expect(details.open).toBe(true)

    screen.getByRole('button', { name: '下一控件' }).focus()
    expect(details.open).toBe(false)
  })

  it('labels its checkbox group for assistive technology', () => {
    render(<MultiSelect value={[]} options={options} placeholder="全部状态" onChange={vi.fn()} />)
    fireEvent.click(screen.getByText('全部状态').closest('summary')!)

    expect(screen.getByRole('group', { name: '全部状态选项' })).toBeTruthy()
  })

  it('disables select-all when options are empty so existing selections are preserved', () => {
    const onChange = vi.fn()
    render(<MultiSelect value={['杭州']} options={[]} placeholder="城市：全部" onChange={onChange} />)
    const checkbox = screen.getByRole('checkbox', { name: '全选' }) as HTMLInputElement
    expect(checkbox.disabled).toBe(true)
    expect(onChange).not.toHaveBeenCalled()
  })
})
