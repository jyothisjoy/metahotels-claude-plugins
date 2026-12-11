export type Task = {
  id: string
  group: string
  group_label: string
  kind: 'run' | 'approve' | 'apply' | 'verify' | 'chrome' | 'hotel'
  title: string
  detail?: string
  done: boolean
  by?: string
  done_on?: string
  gone?: boolean
}

export type Site = { domain: string; open: number; updated: string; tasks: Task[] }

declare module 'claude-code' {
  interface PluginState {
    'hotel-seo-lite': {
      sites: Shaped<Site[]>
      selected: Shaped<string>
      showDone: Shaped<boolean>
    }
  }
}
