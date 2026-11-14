/** A monospace text with line numbers; lines do not wrap, so the numbers stay in step, and a long
 * line scrolls the box sideways with the numbers pinned on the left. Shared by
 * the template editor (spec 010 §3.3) and the TeX document editor (spec 020 §4.1); `marked` — a
 * line to point at (a LaTeX error). */
export function CodeEditor({ value, readOnly, onChange, onKeyDown, marked }: {
  value: string
  readOnly: boolean
  onChange: (value: string) => void
  onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void
  marked?: number | null
}) {
  const rows = value.split('\n')
  const lines = rows.length
  // The textarea is as wide as its longest line: it does not scroll itself, the box does.
  const longest = Math.max(0, ...rows.map((r) => r.replace(/\t/g, '        ').length))
  const font: React.CSSProperties = { fontFamily: 'var(--mantine-font-family-monospace)', fontSize: 12, lineHeight: '18px' }
  return (
    // `flex-start`: a stretched textarea would take the box's (capped) height instead of its lines'.
    <div style={{ display: 'flex', alignItems: 'flex-start', border: '1px solid var(--mantine-color-default-border)', borderRadius: 4, overflow: 'auto', maxHeight: '70vh' }}>
      <pre style={{ ...font, margin: 0, padding: '8px 6px', textAlign: 'right', position: 'sticky', left: 0, zIndex: 1, color: 'var(--mantine-color-dimmed)', userSelect: 'none', background: 'var(--mantine-color-default-hover)' }}>
        {Array.from({ length: lines }, (_, i) => i + 1).map((n) => (
          <div key={n} style={n === marked ? { color: 'var(--mantine-color-red-filled)', fontWeight: 700 } : undefined}>{n}</div>
        ))}
      </pre>
      <textarea value={value} readOnly={readOnly} spellCheck={false} wrap="off" rows={lines}
        onChange={(e) => onChange(e.currentTarget.value)} onKeyDown={onKeyDown}
        style={{ ...font, flex: '1 0 auto', minWidth: `calc(${longest + 1}ch + 16px)`, height: lines * 18 + 16, boxSizing: 'border-box', border: 0, outline: 'none', resize: 'none', padding: 8, background: 'transparent', color: 'inherit', overflow: 'hidden', whiteSpace: 'pre' }} />
    </div>
  )
}
