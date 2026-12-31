import { expect, it } from 'vitest'
import { safeJobUrl } from './platforms'

it('only opens canonical Shixiseng job links', () => {
  const url = 'https://www.shixiseng.com/intern/inn_sample'
  expect(safeJobUrl(url, 'shixiseng')).toBe(url)
  for (const value of [
    'http://www.shixiseng.com/intern/inn_sample',
    'https://www.shixiseng.com.evil.example/intern/inn_sample',
    'https://user@www.shixiseng.com/intern/inn_sample',
    'https://www.shixiseng.com/interns?keyword=Python',
    '/intern/inn_sample',
  ]) expect(safeJobUrl(value, 'shixiseng')).toBe('')
})
