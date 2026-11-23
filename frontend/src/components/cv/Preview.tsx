import { Alert, Button, Code, Group, Loader, Text } from '@mantine/core'
import { useElementSize } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconCopy } from '@tabler/icons-react'
import { type CSSProperties, useEffect, useRef, useState } from 'react'

import { request } from '../../api/client'

/** The A4 page is wider than the column: the HTML frame is scaled to fit its width. */
const PAGE_WIDTH = 830 // 210mm + margins of the screen view

const TEXT_TYPES = ['text/markdown', 'text/plain']

type Shown = { url: string; pdf: boolean } | { text: string } | { error: string; details: string[] }

/** A resume's preview: HTML as is, LaTeX as its PDF, Markdown/TXT as text with «Копировать»;
 * a build error with LuaLaTeX's log instead (spec 010 §2, §3.3, §4.1). `body` — POST it (an
 * unsaved template); `version` — refetch on change; `text` — a text is expected (an HTML page
 * instead means the API is older than the frontend). */
export function CvPreview({ url, body, version, text = false }: { url: string; body?: unknown; version: string; text?: boolean }) {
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
        const response = await request(url, body === undefined ? { signal: abort.signal } : {
          method: 'POST',
          signal: abort.signal,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        const type = response.headers.get('content-type') ?? ''
        if (!response.ok) {
          const data = await response.json().catch(() => null)
          const detail = data?.detail
          setShown({
            error: typeof detail === 'string' ? detail : detail?.message ?? `HTTP ${response.status}`,
            details: Array.isArray(detail?.errors) ? detail.errors : [],
          })
        } else if (TEXT_TYPES.some((t) => type.startsWith(t))) {
          setShown({ text: await response.text() })
        } else if (text) {
          setShown({ error: 'Сервер не отдаёт текст — API старее фронтенда?', details: [] })
        } else {
          const blob = await response.blob()
          objectUrl = URL.createObjectURL(blob)
          setShown({ url: objectUrl, pdf: blob.type === 'application/pdf' })
        }
      } catch (exc) {
        if (!abort.signal.aborted) setShown({ error: exc instanceof Error ? exc.message : String(exc), details: [] })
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
  // The frame takes the box's measured height, so the box's height must not follow the frame:
  // stacked (narrow screen) it is fixed in the CSS (`.cv-preview`), or it would grow a little on
  // every measurement, without end. A text has no frame: its box is as tall as the text.
  const isText = shown !== null && 'text' in shown
  return (
    <div ref={ref} className={`vacancy-split-side cv-preview${isText ? ' cv-preview-text' : ''}`}
      style={{ overflow: isText ? 'auto' : 'hidden', minHeight: 600, position: 'relative' }}>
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
      {shown && 'text' in shown && <TextOutput text={shown.text} />}
      {shown && 'url' in shown && (shown.pdf ? (
        <PreviewFrame url={`${shown.url}#navpanes=0&view=FitH`}
          style={{ display: 'block', width: '100%', height: Math.max(height, 600), border: 0, borderRadius: 8 }} />
      ) : (
        <PreviewFrame url={shown.url}
          style={{ display: 'block', width: PAGE_WIDTH, height: Math.max(height, 600) / scale, border: 0, borderRadius: 8, transform: `scale(${scale})`, transformOrigin: 'top left' }} />
      ))}
    </div>
  )
}

/** The preview document, replaced inside the frame instead of through `src`: a new `src` would
 * add a browser history entry on every rebuild (every edit), so «Назад» would walk the preview's
 * versions before leaving the page (spec 009 §10). */
function PreviewFrame({ url, style }: { url: string; style: CSSProperties }) {
  const ref = useRef<HTMLIFrameElement>(null)
  useEffect(() => {
    const frame = ref.current
    if (!frame) return
    try {
      frame.contentWindow?.location.replace(url)
    } catch {
      // Another origin (not expected for a blob): a history entry is better than no preview.
      frame.src = url
    }
  }, [url])
  return <iframe ref={ref} title="Предпросмотр" style={style} />
}

function TextOutput({ text }: { text: string }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      notifications.show({ message: 'Скопировано в буфер обмена' })
    } catch {
      notifications.show({ color: 'red', message: 'Не удалось скопировать в буфер обмена' })
    }
  }
  return (
    <>
      <Button size="xs" mb="xs" leftSection={<IconCopy size={14} />} onClick={copy}>Копировать</Button>
      <Code block style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{text}</Code>
    </>
  )
}
