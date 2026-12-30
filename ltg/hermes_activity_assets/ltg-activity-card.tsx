import { Codicon } from '@/components/ui/codicon'
import { ExternalLink } from '@/lib/external-link'

import type { LtgActivity } from './ltg-activity-model'

type Source = NonNullable<LtgActivity['page']>
const shell = 'min-w-0 rounded-lg border border-(--ui-stroke-secondary) bg-(--ui-bg-secondary) text-sm text-(--ui-text-primary) dark:bg-[#000]'
const quiet = 'text-xs text-(--ui-text-secondary)'
const focus = 'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-(--ui-accent)'
const disclosure = `cursor-pointer px-3 py-2.5 ${quiet} ${focus}`
const labels: Record<LtgActivity['status'], string> = {
  ready: 'Confirmed', complete: 'Completed', running: 'Running', pending: 'Pending', failed: 'Failed',
  interrupted: 'Interrupted', unknown: 'Unconfirmed'
}
const icons = { model:'server', search:'search', extract:'file-text' } as const

function Duration({ ms }: { ms?: number }) {
  return ms === undefined ? null : <span className={`shrink-0 font-mono ${quiet}`}>{ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`}</span>
}

function SourceRow({ source, excerpt = false }: { source: Source; excerpt?: boolean }) {
  return (
    <div className="grid min-w-0 gap-0.5 wrap-anywhere">
      <div className="font-medium">
        {source.url ? <ExternalLink className={focus} href={source.url} style={{ color: 'var(--ui-accent)', textDecoration: 'underline', textUnderlineOffset: '0.15em' }}>{source.title}</ExternalLink> : source.title}
      </div>
      {source.source && <span className={`font-mono ${quiet}`}>{source.source}</span>}
      {excerpt && source.snippet && <p className={quiet}>{source.snippet}</p>}
    </div>
  )
}

function Status({ activity }: { activity: LtgActivity }) {
  const tone = activity.status === 'failed' ? 'text-(--ui-diff-remove-foreground)' : activity.status === 'ready' ? 'text-(--ui-diff-add-foreground)' : 'text-(--ui-text-secondary)'
  const emphasis = activity.status === 'failed' ? 'border-current font-bold uppercase' : 'border-(--ui-stroke-secondary)'
  return <span className={`rounded border px-1.5 py-0.5 font-mono text-xs ${tone} ${emphasis}`}>{labels[activity.status]}</span>
}

function Extract({ activity }: { activity: LtgActivity }) {
  return (
    <div className="grid gap-1.5 wrap-anywhere">
      {activity.page ? <SourceRow excerpt source={activity.page} /> : <div className="flex flex-wrap items-center gap-2"><Status activity={activity}/><Duration ms={activity.durationMs}/></div>}
      {activity.reason && <p className={quiet}>{activity.reason}</p>}
      {activity.truncated && <p className={quiet}>Extract truncated by the gateway.</p>}
    </div>
  )
}

export function LtgActivityCard({ activity }: { activity: LtgActivity }) {
  const count = activity.results?.length
  return (
    <section aria-label={`LTG ${activity.title}`} className={`${shell}${activity.status === 'failed' ? ' border-s-[3px] border-s-(--ui-diff-remove-foreground)' : ''}`} data-ltg-card={activity.kind}>
      <header className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 px-3 py-2.5">
        <Codicon className="text-(--ui-accent)" name={icons[activity.kind]} />
        <span className="min-w-0 flex-1 font-semibold">{activity.title}</span>
        {count !== undefined ? <span className={quiet}>{count} {count === 1 ? 'result' : 'results'}{count > 2 ? ' · 2 shown' : ''}</span> : <Status activity={activity} />}
        <Duration ms={activity.durationMs} />
      </header>
      {activity.kind === 'extract' && <div className="px-3 pb-3"><Extract activity={activity} /></div>}
      {activity.kind === 'model' && (activity.host || activity.model || activity.reason) && (
        <div className="grid gap-1 px-3 pb-3 wrap-anywhere">
          {activity.host && <span className={quiet}>Host · {activity.host}</span>}
          {activity.model && <strong className="text-base font-semibold">{activity.model}</strong>}
          {activity.reason && <p className={quiet}>{activity.reason}</p>}
        </div>
      )}
      {activity.kind === 'search' && (
        <>
          {(activity.query || activity.reason || count === 0) && <div className="grid gap-1 px-3 pb-2 wrap-anywhere">
            {activity.query && <p className={quiet}>Query: {activity.query}</p>}
            {activity.reason && <p className={quiet}>{activity.reason}</p>}
            {count === 0 && <p className={quiet}>No results returned.</p>}
          </div>}
          {activity.results?.length ? <ol className="divide-y divide-(--ui-stroke-tertiary) border-t border-(--ui-stroke-tertiary) px-3">
            {activity.results.slice(0, 2).map((source, index) => <li className="py-2" key={index}><SourceRow source={source} /></li>)}
          </ol> : null}
          {activity.results && activity.results.length > 2 && <details className="border-t border-(--ui-stroke-tertiary)">
            <summary className={disclosure}>Show {activity.results.length - 2} more</summary>
            <ol className="grid gap-2 px-3 pb-3" start={3}>
              {activity.results.slice(2).map((source, index) => <li key={index}><SourceRow excerpt source={source} /></li>)}
            </ol>
          </details>}
        </>
      )}
    </section>
  )
}

export function LtgExtractGroup({ activities }: { activities: LtgActivity[] }) {
  const failures = activities.filter(activity => activity.status === 'failed' || activity.status === 'interrupted').length
  return (
    <details className={shell} data-ltg-card="extract-group">
      <summary className={`${disclosure} text-sm font-semibold text-(--ui-text-primary)`}>
        Web extracts: {activities.length} pages{failures ? ` · ${failures} not completed` : ''}
      </summary>
      <ol className="divide-y divide-(--ui-stroke-tertiary) border-t border-(--ui-stroke-tertiary) px-3">
        {activities.map((activity, index) => <li className="py-2.5" key={index}><Extract activity={activity} /></li>)}
      </ol>
    </details>
  )
}
