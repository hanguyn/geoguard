import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { Activity, ChartNoAxesCombined, GitCompareArrows, History, LocateFixed, Network, Presentation, PanelLeftClose, PanelLeftOpen, Play, ShieldCheck, Square } from 'lucide-react'

const tabs = [
  { label: 'Kiểm thử', Icon: Activity },
  { label: 'Demo', Icon: Presentation },
  { label: 'So sánh', Icon: GitCompareArrows },
  { label: 'Vị trí gốc', Icon: LocateFixed },
  { label: 'Dashboard', Icon: ChartNoAxesCombined },
  { label: 'Lịch sử', Icon: History },
]

export function GeoSimulator({ panels, tab, onTab, onOpenNetwork, active, ready, action, canStart, onAction, error }: {
  panels: [ReactNode, ReactNode, ReactNode, ReactNode, ReactNode, ReactNode]
  tab: number
  onTab: (index: number) => void
  onOpenNetwork: () => void
  active: boolean
  ready: boolean
  action: 'start' | 'stop' | 'verify' | 'run' | null
  canStart: boolean
  onAction: (action: 'run' | 'stop') => void
  error: string
}) {
  const [collapsed, setCollapsed] = useState(false)
  const id = useId()
  const scroll = useRef<HTMLDivElement>(null)
  const ToggleIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  const toggleLabel = collapsed ? 'Mở bảng điều khiển' : 'Thu gọn bảng điều khiển'

  useEffect(() => { scroll.current?.scrollTo(0, 0) }, [tab])

  function selectTab(index: number) {
    if (index === tab) return
    onTab(index)
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const destinations: Record<string, number> = {
      ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
      Home: 0, End: tabs.length - 1,
    }
    const next = destinations[event.key]
    if (next === undefined) return
    event.preventDefault()
    selectTab(next)
    document.getElementById(`${id}-tab-${next}`)?.focus()
  }

  function run() {
    setCollapsed(false)
    selectTab(0)
    onAction('run')
  }

  return (
    <aside className="simulator glass" aria-label="Bảng điều khiển GeoGuard">
      <header className="simulator-header">
        <span className="brand-icon"><ShieldCheck aria-hidden="true" /></span>
        <div><h1>GeoGuard</h1><p className="brand-subtitle">Kiểm thử điểm danh theo vị trí</p></div>
        <button type="button" className="icon-button" aria-label={toggleLabel} title={toggleLabel}
          aria-controls={`${id}-controls`} aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
          <ToggleIcon aria-hidden="true" />
        </button>
      </header>
      <button type="button" className="button network-entry secondary" onClick={onOpenNetwork}><Network aria-hidden="true" />Mạng &amp; VPN</button>
      <div className="simulator-controls" id={`${id}-controls`} hidden={collapsed}>
        <div className="tab-list" role="tablist" aria-label="Thiết lập GeoGuard">
          {tabs.map(({ label, Icon }, index) => (
            <button type="button" role="tab" key={label} id={`${id}-tab-${index}`}
              aria-selected={tab === index} aria-controls={`${id}-panel-${index}`}
              tabIndex={tab === index ? 0 : -1} onClick={() => selectTab(index)}
              onKeyDown={(event) => navigateTabs(event, index)}>
              <Icon aria-hidden="true" /><span>{label}</span>
            </button>
          ))}
        </div>
        <div className="simulator-scroll" ref={scroll}>
          {panels.map((panel, index) => (
            <div className="tab-panel" key={tabs[index].label} role="tabpanel"
              id={`${id}-panel-${index}`} aria-labelledby={`${id}-tab-${index}`} hidden={tab !== index}>{panel}</div>
          ))}
        </div>
      </div>
      <footer className="session-footer">
        {error && <p className="notice" role="alert">{error}</p>}
        <div className="session-line">
          <span>Phiên mô phỏng</span>
          <span className="session-badge" data-active={active} role="status">
            {action === 'stop' ? 'Đang dừng…' : action === 'start' || action === 'run' ? 'Đang chạy…'
              : action === 'verify' ? 'Đang đánh giá…' : !ready ? 'Chưa đồng bộ' : active ? 'Đang mô phỏng' : 'Đã dừng'}
          </span>
        </div>
        {!canStart && <p className="footer-hint">Chọn tâm vùng và điểm mô phỏng để chạy một ca.</p>}
        <div className="session-actions">
          <button type="button" className="button primary" disabled={!ready || !canStart || action !== null}
            onClick={run}><Play aria-hidden="true" />Chạy &amp; đánh giá</button>
          <button type="button" className="button secondary stop-button" disabled={!active || action !== null}
            onClick={() => onAction('stop')}><Square aria-hidden="true" />Dừng</button>
        </div>
      </footer>
    </aside>
  )
}
