import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { TagsInput } from './tags-input'

afterEach(cleanup)

function Editor({ initial = ['外包'] }: { initial?: string[] }) {
  const [tags, setTags] = useState<string[]>(initial)
  return (
    <>
      <TagsInput value={tags} onChange={setTags} />
      <output>{JSON.stringify(tags)}</output>
    </>
  )
}

describe('TagsInput draft handling', () => {
  it('does not commit the draft when clicking a tag remove button', () => {
    render(<Editor />)
    const draft = screen.getByRole('textbox') as HTMLInputElement
    fireEvent.change(draft, { target: { value: '996' } })
    // Real browser sequence: mousedown on ✕ blurs the input with the button as
    // relatedTarget, then click fires. The unconfirmed draft must not be
    // silently added right before the delete.
    const remove = screen.getByRole('button', { name: '' })
    fireEvent.blur(draft, { relatedTarget: remove })
    fireEvent.click(remove)
    expect(screen.getByRole('status').textContent).toBe('[]')
    expect(draft.value).toBe('996')
  })

  it('commits the draft when focus leaves the component entirely', () => {
    render(
      <>
        <Editor />
        <button type="button">outside</button>
      </>,
    )
    const draft = screen.getByRole('textbox') as HTMLInputElement
    fireEvent.change(draft, { target: { value: '996' } })
    fireEvent.blur(draft, { relatedTarget: screen.getByRole('button', { name: 'outside' }) })
    expect(screen.getByRole('status').textContent).toBe('["外包","996"]')
  })

  it('still commits on Enter and keeps IME composition guard', () => {
    render(<Editor />)
    const draft = screen.getByRole('textbox') as HTMLInputElement
    fireEvent.change(draft, { target: { value: '996' } })
    fireEvent.keyDown(draft, { key: 'Enter' })
    expect(screen.getByRole('status').textContent).toBe('["外包","996"]')
    expect(draft.value).toBe('')
  })

  it('removes only the targeted tag when the draft is empty', () => {
    render(<Editor initial={['外包', '996']} />)
    const buttons = screen.getAllByRole('button')
    fireEvent.click(buttons[0])
    expect(screen.getByRole('status').textContent).toBe('["996"]')
  })
})
