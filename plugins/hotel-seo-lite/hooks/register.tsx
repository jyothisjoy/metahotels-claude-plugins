import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Site, Task } from '../types'

// The SEO checklist of each site in the work folder: <site>/todo.json, written by the hotel-seo-lite tools after
// every on-page step (open problems, proposals to approve, Chrome tasks, changes to verify, facts for the hotel).
// The pane shows the open tasks per activity; pressing a task ticks or unticks it in the file.

const PANE = 'seo-checklist'
const TITLE = 'SEO checklist'
const REFRESH_MS = 15000

// Change the tag when a stored value's fields change: earlier values are then declined.
const sites = atom({ plugin: 'hotel-seo-lite', key: 'sites' } as const, [] as Site[], { shape: 'sites-1' })
const selected = atom({ plugin: 'hotel-seo-lite', key: 'selected' } as const, '', { shape: 'selected-1' })
const showDone = atom({ plugin: 'hotel-seo-lite', key: 'showDone' } as const, false, { shape: 'show-done-1' })

const KIND: Record<Task['kind'], string> = {
  approve: 'approve',
  apply: 'write',
  chrome: 'chrome',
  verify: 'verify',
  hotel: 'hotel',
  run: 'run',
}

type Dollar = EngineInterface

async function workFolder($: Dollar): Promise<string> {
  return String(await $.session.cwd()).replace(/\\/g, '/')
}

async function loadSites($: Dollar): Promise<Site[]> {
  const root = await workFolder($)
  let entries: { name: string; kind: string }[] = []
  try {
    entries = await $.fs.list(root)
  } catch {
    return []
  }
  const out: Site[] = []
  for (const ent of entries) {
    if (ent.kind !== 'dir' || !ent.name.includes('.')) continue
    try {
      const data = JSON.parse(await $.fs.read(`${root}/${ent.name}/todo.json`))
      if (data && Array.isArray(data.tasks)) {
        out.push({
          domain: String(data.domain || ent.name),
          open: Number(data.open) || 0,
          updated: String(data.updated || ''),
          tasks: data.tasks as Task[],
        })
      }
    } catch {
      // no checklist for this folder yet
    }
  }
  return out.sort((a, b) => b.updated.localeCompare(a.updated))
}

async function refresh($: Dollar): Promise<Site[]> {
  const list = await loadSites($)
  await update($, sites, () => list)
  const sel = await read($, selected)
  const first = list[0]
  if (first && !list.some(s => s.domain === sel)) {
    await update($, selected, () => first.domain)
  }
  return list
}

async function toggle($: Dollar, domain: string, id: string): Promise<void> {
  const file = `${await workFolder($)}/${domain}/todo.json`
  const data = JSON.parse(await $.fs.read(file))
  const now = new Date().toISOString().slice(0, 19)
  for (const t of data.tasks as Task[]) {
    if (t.id === id) {
      t.done = !t.done
      t.by = t.done ? 'user' : ''
      t.done_on = t.done ? now : ''
    }
  }
  data.open = (data.tasks as Task[]).filter(t => !t.gone && !t.done).length
  await $.fs.write(file, JSON.stringify(data, null, 1))
  await refresh($)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'seo-checklist',
      description: 'Show the SEO checklist of the hotel sites in this folder (hotel-seo-lite)',
    })
    const list = await refresh($)
    if (list.length) void $.ui.open({ id: PANE, title: TITLE })
    $.clock.every(REFRESH_MS, () => {
      refresh($).catch(() => undefined)
    })
    return next(e)
  })

  on('command.run', { command: 'seo-checklist' }, async $ => {
    const list = await refresh($)
    await $.ui.open({ id: PANE, title: TITLE })
    return {
      text: list.length
        ? `SEO checklist opened: ${list.map(s => `${s.domain} (${s.open} open)`).join(', ')}.`
        : 'No checklist yet: it is written after the first on-page step (/hotel-seo-lite on-page <activity> <domain>).',
    }
  })

  // A hotel-seo-lite step rewrites the checklist: read it again when one ends.
  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    if (String(e.tool).includes('hotel-seo-lite')) refresh($).catch(() => undefined)
    return ran
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const list = await read($, sites)
    const sel = await read($, selected)
    const done = await read($, showDone)
    const site = list.find(s => s.domain === sel) ?? list[0]
    if (!site) {
      return (
        <Box flexDirection="column">
          <Text dimColor>No checklist yet.</Text>
          <Text dimColor>It appears after the first on-page step of a site.</Text>
        </Box>
      )
    }
    const tasks = site.tasks.filter(t => !t.gone && (done || !t.done))
    const groups: { label: string; tasks: Task[] }[] = []
    for (const t of tasks) {
      const g = groups.find(x => x.label === t.group_label)
      if (g) g.tasks.push(t)
      else groups.push({ label: t.group_label, tasks: [t] })
    }
    const nDone = site.tasks.filter(t => !t.gone && t.done).length
    return (
      <Box flexDirection="column">
        {list.length > 1 && (
          <Box flexDirection="row" flexWrap="wrap">
            {list.map(s => (
              <Button
                key={`site-${s.domain}`}
                plain
                onPress={() => update($, selected, () => s.domain)}
              >
                <Text bold={s.domain === site.domain} dimColor={s.domain !== site.domain}>
                  {s.domain} ({s.open}){'  '}
                </Text>
              </Button>
            ))}
          </Box>
        )}
        <Text bold>
          {site.domain}: {site.open} open
        </Text>
        <Button key="show-done" plain onPress={() => update($, showDone, v => !v)}>
          <Text dimColor>{done ? 'Hide' : 'Show'} done ({nDone})</Text>
        </Button>
        {groups.length === 0 && <Text dimColor>Nothing left to do.</Text>}
        {groups.map(g => (
          <Box key={`group-${g.label}`} flexDirection="column" marginTop={1}>
            <Text bold>{g.label}</Text>
            {g.tasks.map(t => (
              <Button key={`task-${t.id}`} plain onPress={() => toggle($, site.domain, t.id)}>
                <Text dimColor={t.done}>
                  {t.done ? '[x]' : '[ ]'} <Text dimColor>{KIND[t.kind] ?? t.kind}</Text> {t.title}
                </Text>
              </Button>
            ))}
          </Box>
        ))}
        <Text dimColor>Updated {site.updated.replace('T', ' ')}. Press a task to tick it.</Text>
      </Box>
    )
  })
}
