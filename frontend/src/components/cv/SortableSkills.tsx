import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent } from '@dnd-kit/core'
import { arrayMove, rectSortingStrategy, SortableContext, sortableKeyboardCoordinates, useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { ActionIcon, Select, Text, Tooltip } from '@mantine/core'
import { IconX } from '@tabler/icons-react'
import { useSkillFilter } from '../../lib/synonyms'

/**
 * A group's skills in a line, comma separated, like in the resume (spec 011 §3.1): dragged to
 * reorder (mouse; keyboard — focus, space, arrows, space), optionally removed and added.
 */
export function SortableSkills({ skills, onReorder, color, label, removeLabel, onRemove, addOptions, onAdd }: {
  skills: string[]
  onReorder: (next: string[]) => void
  /** The text color of a skill (dimmed, highlighted). */
  color?: (skill: string) => string | undefined
  /** What is shown for a skill (an alias, a mark); default — the skill. */
  label?: (skill: string) => string
  removeLabel?: string
  onRemove?: (skill: string) => void
  addOptions?: { group: string; items: string[] }[]
  onAdd?: (skill: string) => void
}) {
  const skillFilter = useSkillFilter()
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    onReorder(arrayMove(skills, skills.indexOf(String(active.id)), skills.indexOf(String(over.id))))
  }
  const options = (addOptions ?? []).filter((g) => g.items.length)
  return (
    <div className="cv-sortable-skills">
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={skills} strategy={rectSortingStrategy}>
          {skills.map((s, i) => (
            <Skill key={s} skill={s} text={label?.(s) ?? s} last={i === skills.length - 1} color={color?.(s)}
              removeLabel={removeLabel} onRemove={onRemove && (() => onRemove(s))} />
          ))}
        </SortableContext>
      </DndContext>
      {onAdd && options.length > 0 && (
        <Select size="xs" w={150} placeholder="+ навык" searchable filter={skillFilter} value={null} data={options}
          onChange={(s) => s && onAdd(s)} comboboxProps={{ width: 240 }} />
      )}
    </div>
  )
}

function Skill({ skill, text, last, color, removeLabel, onRemove }: {
  skill: string
  text: string
  last: boolean
  color?: string
  removeLabel?: string
  onRemove?: () => void
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: skill })
  return (
    <span ref={setNodeRef} className="cv-sortable-skill" {...attributes} {...listeners}
      style={{ transform: CSS.Translate.toString(transform), transition, opacity: isDragging ? 0.5 : 1, zIndex: isDragging ? 1 : undefined }}>
      <Text span fz="11pt" c={color}>{text}</Text>
      {onRemove && (
        <Tooltip label={removeLabel}>
          <ActionIcon size={14} variant="subtle" color="gray" className="cv-sortable-skill-remove"
            onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()} onClick={onRemove}>
            <IconX size={10} />
          </ActionIcon>
        </Tooltip>
      )}
      {!last && <Text span fz="11pt">,</Text>}
    </span>
  )
}
