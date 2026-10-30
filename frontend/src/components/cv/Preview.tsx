import { Alert, Code, Group, Loader, Text } from '@mantine/core'
import { useElementSize } from '@mantine/hooks'
import { useEffect, useState } from 'react'

/** The A4 page is wider than the column: the HTML frame is scaled to fit its width. */
const PAGE_WIDTH = 830 // 210mm + margins of the screen view

type Shown = { url: string; pdf: boolean } | { error: string; details: string[] }

/** A resume's preview: HTML as is, LaTeX as its PDF; a build error with LuaLaTeX's log instead
 * (spec 010 §2, §3.3). `body` — POST it (an unsaved template); `version` — refetch on change. */
export function CvPreview({ url, body, version }: { url: string; body?: unknown; version: string }) {
  const { ref, width, height } = useElementSize()
  const [shown, setShown] = useState<Shown | null>(null)
  const [loading, setLoading] = useState(true)
  const key = `${url}|${version}|${body === undefined ? '' : JSON.stringify(body)}`

  useEffect(() => {
    const abort = new AbortController()
    let objectUrl: string | null = null
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const response = await fetch(url, body === undefined ? { signal: abort.signal } : {
          method: 'POST',
          signal: abort.signal,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        if (!response.ok) {
          const data = await response.json().catch(() => null)
          const detail = data?.detail
          setShown({
            error: typeof detail === 'string' ? detail : detail?.message ?? `HTTP ${response.status}`,
            details: Array.isArray(detail?.errors) ? detail.errors : [],
          })
        } else {
          const blob = await response.blob()
          objectUrl = URL.createObjectURL(blob)
          setShown({ url: objectUrl, pdf: blob.type === 'application/pdf' })
        }
      } catch (exc) {
        if (!abort.signal.aborted) setShown({ error: String(exc), details: [] })
      } finally {
        if (!abort.signal.aborted) setLoading(false)
      }
    }, 300)
    return () => {
      abort.abort()
      clearTimeout(timer)
      if (objectUrl) setTimeout(() => URL.revokeObjectURL(objectUrl!), 1000)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` covers url, body, version
  }, [key])

  const scale = width ? Math.min(1, width / PAGE_WIDTH) : 1
  return (
    <div ref={ref} className="vacancy-split-side" style={{ flex: 6, overflow: 'hidden', minHeight: 600, position: 'relative' }}>
      {loading && (
        <Group gap={6} style={{ position: 'absolute', top: 8, right: 12, zIndex: 1 }}>
          <Loader size="xs" /><Text size="xs" c="dimmed">собирается…</Text>
        </Group>
      )}
      {shown && 'error' in shown && (
        <Alert color="red" title={shown.error}>
          {shown.details.map((d, i) => <Code key={i} block mt={4}>{d}</Code>)}
        </Alert>
      )}
      {shown && 'url' in shown && (shown.pdf ? (
        <iframe title="Предпросмотр" src={`${shown.url}#navpanes=0&view=FitH`}
          style={{ width: '100%', height: Math.max(height, 600), border: 0, borderRadius: 8 }} />
      ) : (
        <iframe title="Предпросмотр" src={shown.url}
          style={{ width: PAGE_WIDTH, height: Math.max(height, 600) / scale, border: 0, borderRadius: 8, transform: `scale(${scale})`, transformOrigin: 'top left' }} />
      ))}
    </div>
  )
}
