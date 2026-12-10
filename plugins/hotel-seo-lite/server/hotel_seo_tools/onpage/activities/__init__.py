"""On-page activities. Each module registers one Activity; the engine (onpage/engine.py) only uses this interface,
so a new activity is a new module listed in MODULES and nothing else.

Activity fields:
  name            command word: /hotel-seo-lite on-page <name> ...
  label           for documents ("Titles and meta descriptions")
  operations      WordPress MCP operations it needs (capabilities.OPERATIONS)
  needs_keywords  whether it uses keyword-map.csv
  check(ctx)      -> {"pages": [...], "missing_translations": [...]} (ctx: engine.Ctx)
  worklist(check) -> [one entry per translation cluster, with every language]
  validate(drafts, check, ctx) -> {key: {"errors": [...], "warnings": [...]}} for a list of drafts
  to_items(drafts, check, ctx) -> change-file items (changes.ITEM_FIELDS)
  rules           one paragraph for Claude, returned with the worklist
  plain           problem code -> the plain words the user sees

Optional hooks (the defaults are the SEO-meta ones titles uses, in onpage/targets.py):
  key(draft)                       the draft's key (default: its url); worklist language entries carry the same "key"
  read_live(caps, items)           {item_id: value the site stores now, or None}
  write_calls(caps, items, value)  [(tool, args, {item_id: id the site reports results by})]; never sent here
  public_value(html, item)         what the public page shows for the item (None: not on the page)
  purge_ids(items)                 post ids whose cache to purge
  status_count(pages), status_label   the "open problems" number per hotel x language in on-page status
  doc                              document overrides: change_table, kept_table, manual_table, method, figures,
                                   xlsx (see onpage/document.py)
"""
from dataclasses import dataclass, field
from importlib import import_module
from typing import Callable

MODULES = ('titles', 'alt_text', 'schema', 'hreflang', 'indexing', 'internal_links', 'headings', 'rooms', 'faq', 'location', 'freshness', 'nap', 'booking', 'redirections')
REGISTRY = {}


@dataclass
class Activity:
    name: str
    label: str
    operations: tuple
    needs_keywords: bool
    check: Callable
    worklist: Callable
    validate: Callable
    to_items: Callable
    rules: str = ''
    fields: tuple = field(default_factory=tuple)
    plain: dict = field(default_factory=dict)       # problem code -> plain words
    key: Callable = None
    read_live: Callable = None
    write_calls: Callable = None
    public_value: Callable = None
    purge_ids: Callable = None
    status_count: Callable = None
    status_label: str = 'Pages with problems'
    unit: str = 'page'                              # what one item is about, for document wording
    doc: dict = field(default_factory=dict)

    def __post_init__(self):
        from .. import targets
        for hook in ('key', 'read_live', 'write_calls', 'public_value', 'purge_ids', 'status_count'):
            if getattr(self, hook) is None:
                setattr(self, hook, getattr(targets, hook))


def register(a):
    REGISTRY[a.name] = a
    return a


def get(name):
    if name not in REGISTRY or not REGISTRY:
        for m in MODULES:
            import_module(f'{__name__}.{m}')
    if name not in REGISTRY:
        raise ValueError(f'no on-page activity "{name}" (activities: {", ".join(sorted(REGISTRY))})')
    return REGISTRY[name]


def names():
    get(MODULES[0])
    return sorted(REGISTRY)
