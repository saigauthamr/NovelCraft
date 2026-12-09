import { useEffect, useState } from 'react'
import {
  BookMarked,
  Compass,
  Feather,
  FlaskConical,
  FolderPlus,
  Network,
  Plus,
  ScrollText,
  Settings,
} from 'lucide-react'
import { api } from './api/client'
import { InteractiveLabs } from './pages/InteractiveLabs'
import { PromiseLedgerPage } from './pages/PromiseLedgerPage'
import { SettingsPage } from './pages/SettingsPage'
import { SpecBeatsPage } from './pages/SpecBeatsPage'
import { StoryBiblePage } from './pages/StoryBiblePage'
import { WritingStudio } from './pages/WritingStudio'
import type { HealthResponse, NavTab, Project } from './types'

const TABS: Array<{ id: NavTab; label: string; icon: typeof Feather }> = [
  { id: 'studio', label: 'Studio', icon: Feather },
  { id: 'labs', label: 'Labs', icon: FlaskConical },
  { id: 'planning', label: 'Spec & Beats', icon: Compass },
  { id: 'promises', label: 'Promises', icon: ScrollText },
  { id: 'bible', label: 'Story Bible', icon: Network },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null)
  const [tab, setTab] = useState<NavTab>('studio')
  const [initialLab, setInitialLab] = useState<string>('develop')

  const [showNewModal, setShowNewModal] = useState(false)
  const [modalMode, setModalMode] = useState<'create' | 'attach'>('create')
  const [titleInput, setTitleInput] = useState('')
  const [pathInput, setPathInput] = useState('')

  const refreshProjects = async () => {
    const list = await api.listProjects()
    setProjects(list)
    if (!activeProjectId && list.length > 0) {
      setActiveProjectId(list[0].id)
    }
  }

  useEffect(() => {
    api.health().then(setHealth).catch(() => {})
    refreshProjects().catch(() => {})
  }, [])

  const activeProject = projects.find((p) => p.id === activeProjectId) ?? null

  const handleSubmitProjectModal = async () => {
    if (!titleInput.trim()) return
    const created =
      modalMode === 'create'
        ? await api.createProject({ title: titleInput.trim(), root_path: pathInput.trim() || undefined })
        : await api.attachProject({ title: titleInput.trim(), root_path: pathInput.trim() })
    setShowNewModal(false)
    setTitleInput('')
    setPathInput('')
    await refreshProjects()
    setActiveProjectId(created.id)
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#111215] text-[#eceae4]">
      {/* Top Navigation Chrome */}
      <header className="flex items-center justify-between border-b border-[#222630] bg-[#14161c] px-4 py-2.5">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <BookMarked className="h-5 w-5 text-[#c9a25e]" />
            <span className="text-sm font-semibold tracking-tight text-[#f7f3ea]">NovelCraft</span>
          </div>

          <div className="flex items-center gap-1.5">
            <select
              aria-label="Active project"
              value={activeProjectId || ''}
              onChange={(e) => setActiveProjectId(e.target.value || null)}
              className="rounded-md border border-[#2a2e3a] bg-[#101217] px-2.5 py-1 text-xs text-[#eceae4]"
            >
              {projects.length === 0 && <option value="">No project selected</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
            <button
              onClick={() => {
                setModalMode('create')
                setShowNewModal(true)
              }}
              className="inline-flex items-center gap-1 rounded-md bg-[#222634] px-2 py-1 text-xs text-[#e5c17d] hover:bg-[#2b3042]"
              title="New story project"
            >
              <Plus className="h-3.5 w-3.5" /> New
            </button>
            <button
              onClick={() => {
                setModalMode('attach')
                setShowNewModal(true)
              }}
              className="inline-flex items-center gap-1 rounded-md bg-[#222634] px-2 py-1 text-xs text-[#b8becb] hover:bg-[#2b3042]"
              title="Attach existing story folder"
            >
              <FolderPlus className="h-3.5 w-3.5" /> Attach
            </button>
          </div>
        </div>

        <nav className="flex items-center gap-1">
          {TABS.map((t) => {
            const Icon = t.icon
            const active = tab === t.id
            return (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'bg-[#c9a25e]/15 text-[#f0d295] ring-1 ring-[#c9a25e]/40'
                    : 'text-[#9ea5b5] hover:bg-[#1e222c] hover:text-white'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            )
          })}
        </nav>

        <div className="flex items-center gap-2 text-[11px] text-[#8c93a3]">
          <span
            className={`h-2 w-2 rounded-full ${health?.neo4j.connected ? 'bg-emerald-400' : 'bg-amber-400'}`}
            title={`Neo4j: ${health?.neo4j.isolation_mode || 'offline'}`}
          />
          <span className="font-mono">{health?.neo4j.isolation_mode || 'offline'}</span>
        </div>
      </header>

      {/* Main Content */}
      <div className="flex-1 overflow-hidden">
        {tab === 'settings' ? (
          <SettingsPage project={activeProject} health={health} onProjectUpdated={refreshProjects} />
        ) : !activeProject ? (
          <div className="flex h-full flex-col items-center justify-center p-8 text-center">
            <BookMarked className="h-12 w-12 text-[#c9a25e]/70" />
            <h1 className="mt-4 text-xl font-semibold text-[#f7f3ea]">Welcome to NovelCraft</h1>
            <p className="mt-2 max-w-md text-sm text-[#9ca3af]">
              Create a new story project or attach an existing Markdown / <code className="text-[#c9a25e]">fiction-craft-skills</code>{' '}
              folder to begin drafting with persistent DozerDB / Neo4j continuity.
            </p>
            <div className="mt-5 flex gap-3">
              <button
                onClick={() => {
                  setModalMode('create')
                  setShowNewModal(true)
                }}
                className="rounded-lg bg-[#c9a25e] px-4 py-2 text-xs font-semibold text-[#111215] hover:bg-[#d8b473]"
              >
                Create New Story
              </button>
              <button
                onClick={() => {
                  setModalMode('attach')
                  setShowNewModal(true)
                }}
                className="rounded-lg border border-[#2d313d] bg-[#181b23] px-4 py-2 text-xs font-medium text-[#eceae4] hover:bg-[#232732]"
              >
                Attach Existing Folder
              </button>
            </div>
          </div>
        ) : tab === 'studio' ? (
          <WritingStudio
            projectId={activeProject.id}
            onNavigateLab={(l) => {
              setInitialLab(l)
              setTab('labs')
            }}
          />
        ) : tab === 'labs' ? (
          <InteractiveLabs projectId={activeProject.id} initialLab={initialLab} />
        ) : tab === 'planning' ? (
          <SpecBeatsPage projectId={activeProject.id} />
        ) : tab === 'promises' ? (
          <PromiseLedgerPage projectId={activeProject.id} />
        ) : (
          <StoryBiblePage projectId={activeProject.id} />
        )}
      </div>

      {/* Create / Attach Project Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#2d313d] bg-[#16181e] p-5 shadow-2xl">
            <h2 className="text-sm font-semibold text-[#f3efe6]">
              {modalMode === 'create' ? 'Create New Story Project' : 'Attach Existing Story Folder'}
            </h2>
            <div className="mt-3 space-y-3 text-xs">
              <div>
                <label className="text-[#9ca3af]">Story Title</label>
                <input
                  value={titleInput}
                  onChange={(e) => setTitleInput(e.target.value)}
                  placeholder="e.g., The Revolution Will Not Be Televised"
                  className="mt-1 w-full rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="text-[#9ca3af]">
                  {modalMode === 'create' ? 'Folder Path (optional — defaults to workspace)' : 'Existing Folder Path on Disk'}
                </label>
                <input
                  value={pathInput}
                  onChange={(e) => setPathInput(e.target.value)}
                  placeholder="/projects/my-novel"
                  className="mt-1 w-full rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-2 font-mono text-white"
                />
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={() => setShowNewModal(false)}
                className="rounded-md border border-[#2d313d] px-3 py-1.5 text-xs text-[#c4c0b7]"
              >
                Cancel
              </button>
              <button
                onClick={handleSubmitProjectModal}
                className="rounded-md bg-[#c9a25e] px-3.5 py-1.5 text-xs font-semibold text-[#111215]"
              >
                {modalMode === 'create' ? 'Create Project' : 'Attach Folder'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
