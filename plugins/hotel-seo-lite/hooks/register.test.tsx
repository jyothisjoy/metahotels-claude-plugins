import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'hotel-seo-lite',
  component: 'Pane',
  requestId: 'seo-checklist',
  props: {
    title: 'SEO checklist',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

const TODO = {
  domain: 'example-hotel.com',
  updated: '2026-12-12T10:00:00',
  open: 2,
  tasks: [
    { id: 'titles:open', group: 'titles', group_label: 'Titles and meta descriptions', kind: 'run',
      title: '6 open problem(s): draft the fixes', done: false },
    { id: 'chrome:c1:i1', group: 'headings', group_label: 'Headings', kind: 'chrome',
      title: '/room/x/ (en): Private Chalet with Pool', done: false },
    { id: 'verify:c0', group: 'headings', group_label: 'Headings', kind: 'verify',
      title: 'Check change c0 on the public site (3 of 3 live)', done: true, by: 'check' },
  ],
}

test('the pane lists the open tasks of a site by activity, and a press ticks one', async ($, on) => {
  let written = ''
  on('session.cwd', () => ({ value: '/work' }))
  on('fs.list', () => ({ value: [{ name: 'example-hotel.com', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('fs.read', () => ({ value: written || JSON.stringify(TODO) }))
  on('fs.write', (_, e) => {
    written = e.text
    return { value: undefined }
  })
  on('command.register', () => ({ value: { command: 'seo-checklist' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('clock.every', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/work', surface: 'desktop', isInteractive: true })

  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const view = await $.ui.mount({ ...PANE, surface })
    expect((await view.find({ type: 'Text', text: /example-hotel\.com: 2 open/ }))?.text).toBeTruthy()
    expect(await view.find({ type: 'Text', text: /Private Chalet with Pool/ })).toBeTruthy()
    expect(await view.find({ type: 'Text', text: /3 of 3 live/ })).toBeFalsy()
    await view.unmount()
  }

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  await ui.press({ key: 'task-chrome:c1:i1' })
  expect(JSON.parse(written).tasks.find((t: { id: string }) => t.id === 'chrome:c1:i1').done).toBe(true)
  expect(JSON.parse(written).open).toBe(1)
  await ui.unmount()
})
