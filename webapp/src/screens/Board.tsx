import {
  DndContext, type DragEndEvent, DragOverlay, KeyboardSensor, MouseSensor, TouchSensor, useDraggable, useDroppable,
  useSensor, useSensors,
} from '@dnd-kit/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import type { Schemas } from '../api/client'
import { t } from '../i18n'
import { money, shortDate } from '../lib/format'
import { upper } from '../lib/status'
import { haptic } from '../telegram'
import { StatusSheet, useSetStatus } from '../ui/parts'

type Project = Schemas['Project']
type Status = Project['status']

function Card({ project, today, onMove, overlay }: { project: Project; today: string; onMove?: () => void; overlay?: boolean }) {
  const navigate = useNavigate()
  const drag = useDraggable({ id: overlay ? `overlay-${project.id}` : project.id, disabled: overlay })
  const day = project.deadline ?? project.shoot_date
  return (
    <div
      ref={drag.setNodeRef} {...drag.listeners} data-project={overlay ? undefined : project.id}
      className={`rounded-2xl bg-card p-3 select-none ${overlay ? 'shadow-xl' : ''} ${drag.isDragging ? 'opacity-30' : ''}`}
      style={{ WebkitTouchCallout: 'none' }}
    >
      <button type="button" className="block w-full text-left" onClick={() => navigate(`/projects/${project.id}`)}>
        <span className="block font-medium break-words">{project.title}</span>
        <span className="block text-sm text-hint">{[project.client_name, day && shortDate(day, today)].filter(Boolean).join(' · ')}</span>
        {project.debt > 0 && <span className="block text-sm">{t.projects.debt}: {money(project.debt)}</span>}
      </button>
      <button type="button" onClick={onMove} aria-label={`${t.projects.move}: ${project.title}`} className="mt-1 min-h-9 text-sm font-medium text-accent-ink">
        {t.projects.move} →
      </button>
    </div>
  )
}

function Column({ status, projects, today, onMove }: { status: Status; projects: Project[]; today: string; onMove: (p: Project) => void }) {
  const drop = useDroppable({ id: status })
  return (
    <section ref={drop.setNodeRef} aria-label={status} className={`flex w-[78vw] max-w-72 shrink-0 snap-center flex-col gap-2 rounded-2xl p-2 ${drop.isOver ? 'bg-accent/20' : 'bg-ink/5'}`}>
      <h2 className="flex justify-between px-1 text-sm font-medium"><span>{upper(status)}</span><span className="text-hint">{projects.length}</span></h2>
      {projects.map((p) => <Card key={p.id} project={p} today={today} onMove={() => onMove(p)} />)}
    </section>
  )
}

export default function Board({ projects, statuses, today }: { projects: Project[]; statuses: Status[]; today: string }) {
  const [dragging, setDragging] = useState<Project | null>(null)
  const [moving, setMoving] = useState<Project | null>(null)
  const change = useSetStatus()
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 8 } }),
    // Uzoq bosish: oddiy surish ustunlarni aylantiraveradi
    useSensor(TouchSensor, { activationConstraint: { delay: 300, tolerance: 8 } }),
    useSensor(KeyboardSensor),
  )
  const finish = ({ active, over }: DragEndEvent) => {
    setDragging(null)
    const project = projects.find((p) => p.id === active.id)
    const status = over?.id as Status | undefined
    if (project && status && status !== project.status) change.mutate({ project, status })
  }
  return (
    <>
      <p className="text-sm text-hint">{t.projects.drag}</p>
      <DndContext
        sensors={sensors} onDragEnd={finish} onDragCancel={() => setDragging(null)}
        onDragStart={({ active }) => {
          haptic.select()
          setDragging(projects.find((p) => p.id === active.id) ?? null)
        }}
      >
        <div className={`no-scrollbar -mx-4 flex items-start gap-3 overflow-x-auto px-4 ${dragging ? '' : 'snap-x snap-mandatory'}`}>
          {statuses.map((status) => (
            <Column key={status} status={status} today={today} projects={projects.filter((p) => p.status === status)} onMove={setMoving} />
          ))}
        </div>
        <DragOverlay>{dragging && <Card project={dragging} today={today} overlay />}</DragOverlay>
      </DndContext>
      {moving && <StatusSheet project={moving} statuses={statuses} onClose={() => setMoving(null)} />}
    </>
  )
}
