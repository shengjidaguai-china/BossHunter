import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { Slider } from './slider'

afterEach(cleanup)

it('avoids NaN when max <= min and clamps out-of-range percentages', () => {
  const { rerender } = render(<Slider value={5} min={5} max={5} onChange={vi.fn()} />)
  const slider = screen.getByRole('slider')
  expect(slider.style.background).toContain('0%')
  expect(slider.style.background).not.toContain('NaN')

  rerender(<Slider value={150} min={0} max={100} onChange={vi.fn()} />)
  expect(slider.style.background).toContain('100%')
  expect(slider.style.background).not.toContain('150%')
})
