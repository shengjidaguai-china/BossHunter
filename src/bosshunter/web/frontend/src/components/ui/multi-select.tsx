import { useEffect, useRef } from 'react'
import { cn } from '@/lib/utils'

interface MultiSelectOption {
  value: string
  label: string
}

interface MultiSelectProps {
  value: string[]
  options: MultiSelectOption[]
  placeholder: string
  onChange: (value: string[]) => void
  className?: string
  compact?: boolean
}

export function MultiSelect({ value, options, placeholder, onChange, className, compact = false }: MultiSelectProps) {
  const detailsRef = useRef<HTMLDetailsElement>(null)
  const triggerRef = useRef<HTMLElement>(null)
  const labelByValue = new Map(options.map(option => [option.value, option.label]))
  const selectedLabels = value.map(item => labelByValue.get(item) ?? item)
  const summary = selectedLabels.length === 0
    ? placeholder
    : selectedLabels.join('、')
  const allSelected = options.length > 0 && options.every(option => value.includes(option.value))

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || !detailsRef.current?.open) return
      event.preventDefault()
      event.stopPropagation()
      detailsRef.current.open = false
      triggerRef.current?.focus()
    }
    const closeOnOutsideClick = (event: PointerEvent) => {
      if (detailsRef.current?.open && event.target instanceof Node && !detailsRef.current.contains(event.target)) {
        detailsRef.current.open = false
      }
    }
    const closeOnOutsideFocus = (event: FocusEvent) => {
      if (detailsRef.current?.open && event.target instanceof Node && !detailsRef.current.contains(event.target)) {
        detailsRef.current.open = false
      }
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOnOutsideClick)
    document.addEventListener('focusin', closeOnOutsideFocus)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOnOutsideClick)
      document.removeEventListener('focusin', closeOnOutsideFocus)
    }
  }, [])

  return (
    <details ref={detailsRef} aria-label={`${placeholder}选项`} className={cn('relative min-w-0', className)}>
      <summary
        ref={triggerRef}
        className={cn(
          'flex h-9 w-full cursor-pointer list-none items-center justify-between rounded-md border border-card-border bg-card px-3 py-1 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 [&::-webkit-details-marker]:hidden',
          compact && 'h-7 px-2 text-xs',
        )}
        title={selectedLabels.length > 0 ? selectedLabels.join('、') : placeholder}
      >
        <span className="truncate">{summary}</span>
        <span className="ml-2 text-muted">⌄</span>
      </summary>
      <div className="absolute z-20 mt-1 max-h-64 w-full min-w-36 overflow-y-auto rounded-md border border-card-border bg-card p-1 shadow-xl">
        <div className="flex items-center gap-2 border-b border-card-border px-2 py-1.5 text-xs font-bold text-foreground">
          <label className="flex cursor-pointer items-center gap-2 hover:text-primary">
            <input
              type="checkbox"
              checked={allSelected}
              disabled={options.length === 0}
              onChange={() => {
                if (options.length === 0) return
                onChange(allSelected ? [] : options.map(option => option.value))
              }}
              className="h-3.5 w-3.5 accent-primary"
            />
            <span>全选</span>
          </label>
          {value.length > 0 && (
            <button type="button" className="ml-auto font-normal text-muted hover:text-primary" onClick={() => onChange([])}>清空</button>
          )}
        </div>
        {options.map(option => (
          <label key={option.value} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-xs text-foreground hover:bg-surface">
            <input
              type="checkbox"
              aria-label={option.label}
              checked={value.includes(option.value)}
              onChange={() => onChange(value.includes(option.value) ? value.filter(item => item !== option.value) : [...value, option.value])}
              className="h-3.5 w-3.5 accent-primary"
            />
            <span>{option.label}</span>
          </label>
        ))}
      </div>
    </details>
  )
}
