import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { CityMultiSelect } from './CityMultiSelect'

afterEach(cleanup)

it('shows a hint when more than 80 cities match', () => {
  const options = Array.from({ length: 95 }, (_, index) => ({
    name: `城市${index}`,
    code: String(100000 + index),
  }))
  render(
    <CityMultiSelect options={options} value={[]} onChange={vi.fn()} onRefresh={vi.fn()} refreshing={false} message="" />,
  )
  expect(screen.getByText('仅显示前 80 / 95 个匹配城市，请输入关键词缩小范围。')).toBeTruthy()
})
