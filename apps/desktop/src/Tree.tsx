import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { AssemblyData, FindingData, Instance } from './api';
import { childrenOf, concerns, partOf } from './model';

type Props = {
  assembly: AssemblyData;
  findings: FindingData[];
  selectedId: string | null;
  shown: Set<string>;
  hidden: Set<string>;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
};
type Row = { item: Instance; depth: number; branch: boolean; open: boolean };

const Eye = ({ off }: { off: boolean }) => (
  <svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true">
    <path d="M1.5 8S4 3.8 8 3.8 14.5 8 14.5 8 12 12.2 8 12.2 1.5 8 1.5 8Z" />
    <circle cx="8" cy="8" r="1.9" />
    {off && <path d="M2.5 13.5l11-11" />}
  </svg>
);

export function Tree({ assembly, findings, selectedId, shown, hidden, onSelect, onToggle }: Props) {
  const [query, setQuery] = useState('');
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const list = useRef<HTMLDivElement>(null);
  const wanted = query.trim().toLowerCase();

  const rows = useMemo(() => {
    const children = childrenOf(assembly.instances);
    const matches = (i: Instance) =>
      `${i.slug} ${partOf(assembly, i).slug} ${partOf(assembly, i).family}`.toLowerCase().includes(wanted);
    const walk = (parent: string | null, depth: number): Row[] =>
      (children.get(parent) ?? []).flatMap((item) => {
        const below = walk(item.instance_id, depth + 1);
        // While searching, keep the ancestors of a match so its place stays clear.
        if (wanted && !matches(item) && !below.length) return [];
        const open = Boolean(wanted) || !closed.has(item.instance_id);
        const branch = children.has(item.instance_id);
        return [{ item, depth, branch, open }, ...(open ? below : [])];
      });
    return walk(null, 1);
  }, [assembly, wanted, closed]);

  const severity = useMemo(() => {
    const worst = new Map<string, 'error' | 'warning'>();
    for (const f of findings) {
      for (const item of assembly.instances) {
        const id = item.instance_id;
        if (concerns(f, item) && worst.get(id) !== 'error') worst.set(id, f.severity);
      }
    }
    return worst;
  }, [assembly, findings]);

  // Opening ancestors keeps a part picked in the viewport visible here.
  useEffect(() => {
    if (!selectedId) return;
    const byId = new Map(assembly.instances.map((i) => [i.instance_id, i]));
    const above = new Set<string>();
    for (let id = byId.get(selectedId)?.parent_id; id; id = byId.get(id)?.parent_id) above.add(id);
    setClosed((old) => ([...above].some((id) => old.has(id)) ? new Set([...old].filter((id) => !above.has(id))) : old));
  }, [selectedId, assembly]);
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [selectedId, rows]);

  const tabStop = rows.some((r) => r.item.instance_id === selectedId) ? selectedId : rows[0]?.item.instance_id;

  function setOpen(id: string, open: boolean) {
    setClosed((old) => {
      const next = new Set(old);
      if (open) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function onKeyDown(event: KeyboardEvent) {
    const at = rows.findIndex((r) => r.item.instance_id === tabStop);
    const row = rows[at];
    if (!row) return;
    let to: string | null | undefined;
    if (event.key === 'ArrowDown') to = rows[selectedId ? at + 1 : at]?.item.instance_id;
    else if (event.key === 'ArrowUp') to = rows[at - 1]?.item.instance_id;
    else if (event.key === 'Home') to = rows[0].item.instance_id;
    else if (event.key === 'End') to = rows.at(-1)!.item.instance_id;
    else if (event.key === 'ArrowRight') {
      if (row.branch && !row.open) setOpen(row.item.instance_id, true);
      else if (row.branch) to = rows[at + 1]?.item.instance_id;
    } else if (event.key === 'ArrowLeft') {
      if (row.branch && row.open && !wanted) setOpen(row.item.instance_id, false);
      else to = row.item.parent_id;
    } else if (event.key === 'Enter' || event.key === ' ') to = row.item.instance_id;
    else return;
    event.preventDefault();
    if (!to) return;
    onSelect(to);
    list.current?.querySelector<HTMLElement>(`[data-id="${to}"]`)?.focus();
  }

  return (
    <section className="panel tree" aria-label="Assembly">
      <header>
        <h2>Assembly</h2>
        <span className="muted">{assembly.instances.length} {assembly.instances.length === 1 ? 'instance' : 'instances'}</span>
      </header>
      <input
        type="search"
        aria-label="Search the assembly"
        placeholder="Search name, part or family"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="scroll" role="tree" aria-label="Assembly tree" ref={list} onKeyDown={onKeyDown}>
        {rows.map(({ item, depth, branch, open }) => {
          const id = item.instance_id;
          const part = partOf(assembly, item);
          const worst = severity.get(id);
          const off = hidden.has(id);
          return (
            <div
              key={id}
              role="treeitem"
              aria-level={depth}
              aria-selected={id === selectedId}
              aria-expanded={branch ? open : undefined}
              aria-label={`${item.slug}${worst ? `, has ${worst}` : ''}${shown.has(id) ? '' : ', not shown'}`}
              tabIndex={id === tabStop ? 0 : -1}
              data-id={id}
              className={shown.has(id) ? 'row' : 'row dim'}
              style={{ paddingLeft: 6 + (depth - 1) * 14 }}
              onClick={() => onSelect(id)}
            >
              <span
                className="twist"
                aria-hidden="true"
                onClick={(e) => {
                  if (!branch || wanted) return;
                  e.stopPropagation();
                  setOpen(id, !open);
                }}
              >
                {branch ? (open ? '▾' : '▸') : ''}
              </span>
              <span className="name">{item.slug}</span>
              {part.slug !== item.slug && <span className="part">{part.slug}</span>}
              {worst && <span className={`mark ${worst}`} aria-hidden="true" />}
              <button
                tabIndex={-1}
                className="eye"
                aria-label={`${off ? 'Show' : 'Hide'} ${item.slug}`}
                aria-pressed={off}
                title={off ? 'Show (H)' : 'Hide (H)'}
                onClick={(e) => {
                  e.stopPropagation();
                  onToggle(id);
                }}
              >
                <Eye off={off} />
              </button>
            </div>
          );
        })}
        {rows.length === 0 && (
          <p className="empty">{wanted ? `Nothing matches “${query.trim()}”.` : 'No instances yet.'}</p>
        )}
      </div>
    </section>
  );
}
