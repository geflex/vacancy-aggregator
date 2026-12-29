import { PurposeHint } from './PurposeHint'
import { ActionIcon, Group, Select, Tooltip, Text } from "@mantine/core";
import { itemPath } from "./library/query";
import { IconCamera, IconFileText, IconExternalLink, IconFileCv, IconFileTypography } from "@tabler/icons-react";
import type { CvLibraryKind, CvPurpose, CvSnapshotOut, CvVariantOut } from "../../api/types";
import { useEffect, useRef, useState } from "react";

export const PROFILE = 'profile'

export type GenericCvId = 'profile' | string

export type CvSelectItem<T extends GenericCvId> =
  | T
  | { value: T; label: string; disabled?: boolean };

export interface CvSelectGroup<T extends GenericCvId> {
  group: string;
  items: CvSelectItem<T>[];
}

export type CvSelectData<T extends GenericCvId> = (
  | CvSelectItem<T>
  | CvSelectGroup<T>
)[];

interface CvSelectProps<T extends GenericCvId> {
  label: string;
  onChange: (value: T) => void;
  data: CvSelectData<T>;
  value: T | null;
  style?: React.CSSProperties;
  // В renderOption приходит ComboboxItem, но o.value там можно сузить до T
  renderRightOptionSection?: (item: { value: T }) => React.ReactNode;
  description?: string | null;
  placeholder?: string;
  required?: boolean;
  purposeOf?: (id: T) => CvPurpose | undefined
  optionName?: (id: T) => string | undefined
  wanted?: Set<string>
}

export function CvSelect<T extends GenericCvId>({
  label,
  onChange,
  data,
  value,
  style,
  renderRightOptionSection,
  description = null,
  placeholder = undefined,
  required = false,
  purposeOf,
  optionName,
  wanted = new Set<string>(),
}: CvSelectProps<T>) {
  const [hint, setHint] = useState<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const hold = () => window.clearTimeout(timer.current)
  const hide = () => { hold(); setHint(null) }
  const deferHide = () => { hold(); timer.current = window.setTimeout(hide, 180) }
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const purpose = (id: T, selected = false) => {
    const item = purposeOf?.(id)
    const key = selected ? 'selected:' + id : id
    return item && <PurposeHint item={item} wanted={wanted} active={hint === key}
      show={() => { hold(); setHint(key) }} hide={hide} deferHide={deferHide} hold={hold} />
  }
  const sectionRef = useRef<HTMLDivElement>(null)
  const [sectionWidth, setSectionWidth] = useState(0)

  useEffect(() => {
    const el = sectionRef.current
    if (!el) return

    // Следим за реальным изменением размера Group (включая ресайз бейджа внутри)
    const observer = new ResizeObserver(([entry]) => {
      // borderBoxSize учитывает контент + padding (px="xs")
      const width =
        entry.borderBoxSize?.[0]?.inlineSize ??
        el.getBoundingClientRect().width
      setSectionWidth(Math.ceil(width))
    })

    observer.observe(el);
    return () => observer.disconnect();
  }, [])

  return (
    <Select
      label={label}
      required={required}
      style={style}
      searchable
      // ScrollArea's table expands all rows to the longest name, clipping the scores.
      withScrollArea={false}
      onDropdownClose={hide}
      onSearchChange={hide}
      onKeyDownCapture={event => {
        if (event.key === 'Escape' && hint) {
          event.stopPropagation()
          hide()
        }
      }}
      onKeyUp={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        const active = document.getElementById(event.currentTarget.getAttribute('aria-activedescendant') ?? '')
        hold()
        const id = active?.querySelector<HTMLElement>('[data-cv-id]')?.dataset.cvId as T | undefined
        const item = id && purposeOf?.(id)
        setHint(id && item && (item.note?.trim() || item.specializations?.length) ? id : null)
      }}
      value={value}
      onChange={(val) => {
        if (val !== null) {
          onChange(val as T);
        }
      }}
      allowDeselect={false}
      data={data}
      description={description}
      placeholder={placeholder}
      rightSectionWidth="auto"
      rightSectionPointerEvents="all"
      styles={{
        wrapper: { containerType: 'inline-size' },
        dropdown: { containerType: 'inline-size', maxHeight: 280, overflowY: 'auto' },
        section: {
          right: 0,
        },
        input: {
          // Текст обрезается ровно до левой границы rightSection
          paddingInlineEnd: sectionWidth > 0 ? sectionWidth : undefined,
        },
      }}
      leftSection={value && (<GenericCvIcon genericId={value} />)}
      rightSection={
        <Group ref={sectionRef} justify="flex-end" wrap="nowrap" gap={4} px="xs">
          {value && purpose(value, true)}
          {value && renderRightOptionSection?.({ value })}
          <GenericOpenCvButton genericId={value} />
        </Group>
      }
      renderOption={({ option }) => {
        const name = optionName?.(option.value)
        const suffix = name && option.label.startsWith(name) ? option.label.slice(name.length) : ''
        return (
          <Group gap="xs" wrap="nowrap" justify="space-between" w="100%" miw={0}>
            <Group gap={6} wrap="nowrap" data-cv-id={option.value} miw={0} style={{ flex: 1 }}>
              <GenericCvIcon genericId={option.value} />
              {suffix ? (
                <Group component="span" title={option.label} miw={0} wrap="nowrap" gap={0} style={{ flex: 1 }}>
                  <Text span size="sm" truncate>{name}</Text>
                  <Text span size="xs" truncate maw="65%" style={{ flexShrink: 0, whiteSpace: 'pre' }}>{suffix}</Text>
                </Group>
              ) : <Text size="sm" truncate title={option.label}>{option.label}</Text>}
            </Group>
            {purpose(option.value)}
            {renderRightOptionSection?.(option)}
          </Group>
        )
      }}
    />
  )
}

export type GenericCvIdParsed = 
  {kind: CvLibraryKind, id: number} | 
  {kind: "external", id: number } | 
  {kind: "profile", id?: undefined}

export type GenericCvKind = GenericCvIdParsed['kind']


export function hasPlatform(variant: CvVariantOut | CvSnapshotOut, platform: string) {
  return Number(variant.external_cvs.some((cv) => cv.platform === platform))
}


export function parseGenericCvId(genericId: GenericCvId | null): GenericCvIdParsed | null {
  if (!genericId) return null

  const parsed = (
    genericId.startsWith('v:') ? {kind: "variant", id: Number(genericId.slice(2))} as const :
    genericId.startsWith('d:') ? {kind: "document", id: Number(genericId.slice(2))} as const :
    genericId.startsWith('s:') ? {kind: "snapshot", id: Number(genericId.slice(2))} as const :
    genericId.startsWith('f:') ? {kind: 'file', id: Number(genericId.slice(2))} as const :
    genericId.startsWith('ext:') ? {kind: "external", id: Number(genericId.slice(4))} as const :
    genericId === PROFILE ? {kind: "profile"} as const :
    null
  )

  return parsed
}

export function buildGenericCvId(parsedId: GenericCvIdParsed): GenericCvId {
  const {kind, id = null} = parsedId
  if (kind === "file") return `f:${id}`
  if (kind === "variant") return `v:${id}`
  if (kind === "document") return `d:${id}`
  if (kind === "snapshot") return `s:${id}`
  if (kind === "external") return `ext:${id}`
  if (kind === "profile") return PROFILE
  throw Error(`invalid cv kind: '${kind}'`)
}

function GenericCvIcon({ genericId } : { genericId: GenericCvId | null }) {
  const parsed = parseGenericCvId(genericId)
  if (parsed?.kind === "file") return <IconFileText size={16} style={{ flexShrink: 0 }} />
  if (parsed?.kind === "variant") 
    return <IconFileCv style={{flexShrink: 0}} size={16} color="var(--mantine-color-blue-6)" />
  if (parsed?.kind === "snapshot" || parsed?.kind === "external") 
    return <IconCamera style={{ flexShrink: 0 }} size={14} color="var(--mantine-color-teal-6)" />
  if (parsed?.kind === "document") 
    return <IconFileTypography style={{ flexShrink: 0 }} size={14} color="var(--mantine-color-violet-6)" />
  return null
}

function GenericOpenCvButton({ genericId }: { genericId: GenericCvId | null }) {
  const parsed = parseGenericCvId(genericId)
  if (parsed === null) return null

  return <Tooltip label="Открыть">
    <ActionIcon
      component="a"
      href={parsed?.kind === "external" ? '/cv/external' : parsed?.kind === PROFILE ? '/cv/profile' : itemPath(parsed)}
      target="_blank"
      rel="noopener noreferrer"
      size="sm"
      variant="subtle"
      color="gray"
      aria-label="Открыть"
    >
      <IconExternalLink size={16} />
    </ActionIcon>
  </Tooltip>
}