// How vehicles are built: the public rules and those of this computer. A person decides about each proposal of an AI.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, type ApiError } from './api';
import type { BuildRules as Rules, ProjectSummary, Rule, RuleEntry, RuleStep } from './contracts.gen';
import { checkInWords, LIMITS, limitsOf, parseMm, when } from './model';

type Check = NonNullable<Rule['check']>;
const PERSON = 'A person looks'; // What the studio says for a rule without a check of its own.

/** Buttons rest for a moment when a list has moved, so that a click meant for one entry cannot decide about another. */
export function useRest(): [boolean, () => void] {
  const [resting, setResting] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  const rest = useCallback(() => {
    clearTimeout(timer.current);
    setResting(true);
    timer.current = window.setTimeout(() => setResting(false), REST_MS);
  }, []);
  return [resting, rest];
}
const REST_MS = 700; // Longer than a double click.
/** The public rule that a rule takes the place of, for its own parts, and the version of it that was read. */
const replacesOf = (rule: Rule) => rule.replaces ?? null;
const forParts = (rule: Rule) => (rule.parts?.length ? `for ${rule.parts.join(', ')}` : 'for all parts');
/** The projects with the vehicle of a rule. null: the rule is for every vehicle. undefined: the service knows no such rules. */
const projectsOf = (entry: RuleEntry) => entry.projects;
const names = (some: { name: string }[]) => `${some.length === 1 ? 'project' : 'projects'} ${some.map((p) => `“${p.name}”`).join(' and ')}`;
/** The vehicles that a rule counts for. */
const vehiclesOf = (entry: RuleEntry) => {
  const some = projectsOf(entry);
  return !some ? 'all vehicles' : some.length ? `only the vehicle of ${names(some)}` : 'only one vehicle, which no project has any more';
};
const STATES: Record<string, string> = { proposed: 'proposed', active: 'in force', withdrawn: 'withdrawn', replaced: 'replaced' };
const PEOPLE: Record<string, string> = { person: 'a person', ai: 'an AI' };
const WAYS: Record<string, string> = {
  api: 'through this window or another program with its access',
  mcp: 'through the connection for AI programs (MCP)',
  cli: 'on the command line',
  code: 'by a script that went past the service',
};
/** A word that the window does not know is shown as it is. */
const inWords = (words: Record<string, string>, given: string | null) => (given === null ? 'not recorded' : Object.hasOwn(words, given) ? words[given] : `“${given}”`);

/** Who made each version of a rule, newest first. */
function History({ id, steps }: { id: string; steps: RuleStep[] }) {
  if (!steps.length) return null; // Public rules have none, and an older service tells nothing.
  return (
    <details className="history">
      <summary>
        History<span className="sr"> of rule {id}</span>
      </summary>
      <ul aria-label={`History of rule ${id}`}>
        {steps.toReversed().map((step) => (
          <li key={step.version}>
            Version {step.version}, {whenKnown(step.recorded_at)}: {inWords(STATES, step.state)}. By: {inWords(PEOPLE, step.by)}. How: {inWords(WAYS, step.way)}.
          </li>
        ))}
      </ul>
      {steps[0].version > 1 && <p className="hint">Older versions are kept but not listed here.</p>}
      <p className="hint">This is a trace, not proof of who decided: a script on this computer can write anything here.</p>
    </details>
  );
}
const whenKnown = (utc: string) => (Number.isNaN(Date.parse(utc)) ? 'time not readable' : when(utc));
const versions = ({ rules }: Rules) => Object.fromEntries(rules.map(({ rule }) => [rule.rule_id, rule.version]));

export function BuildRules() {
  const [open, setOpen] = useState(false);
  const opened = useRef(false);
  const [list, setList] = useState<Rules | null>(null);
  const [error, setError] = useState('');
  const [told, setTold] = useState('');
  const [sending, setSending] = useState(false);
  const [resting, rest] = useRest();
  const busy = sending || resting;
  /** The version of each rule that the person has seen. Nobody decides about another one before they have read it. */
  const [read, setRead] = useState<Record<string, number | undefined>>({});
  const shown = useRef('');
  /** The rule that is being changed as the person read it, or a new one. */
  const [edited, setEdited] = useState<Rule | 'new' | null>(null);
  const [asked, setAsked] = useState<Rule | null>(null);
  const latest = useRef(0);
  /** The same request keeps its key until it is answered, so a retry cannot act twice. */
  const keys = useRef(new Map<string, string>());

  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await api.buildRules();
      if (request === latest.current) {
        const content = JSON.stringify(next);
        if (content !== shown.current) {
          shown.current = content;
          setList(next);
          rest();
        }
        if (!opened.current) setRead(versions(next));
        setError('');
      }
    } catch (e) {
      // An older service has no rules.
      if (request === latest.current && (e as ApiError).status !== 404) setError(`The build rules could not be loaded. ${(e as ApiError).message}`);
    }
  }, [rest]);
  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => {
      latest.current = -1;
      window.removeEventListener('focus', onFocus);
    };
  }, [load]);

  /** Returns whether it was saved. */
  async function send(what: unknown, act: (key: string) => Promise<Rule>, done: (rule: Rule) => string, replacing = false): Promise<boolean> {
    const content = JSON.stringify(what);
    const key = keys.current.get(content) ?? crypto.randomUUID();
    keys.current.set(content, key);
    setSending(true);
    setTold('');
    let wrong = '';
    try {
      const rule = await act(key);
      setRead((now) => ({ ...now, [rule.rule_id]: rule.version }));
      setTold(done(rule));
      keys.current.delete(content);
    } catch (e) {
      const { status, code, message } = e as ApiError;
      if (status !== 0) keys.current.delete(content);
      wrong =
        status === 0
          ? `No answer arrived. ${message} Try the same again. It cannot be saved twice.`
          : code === 'stale_version'
            ? replacing // More than one thing can be out of date, and the service says which.
              ? `Nothing was saved. ${message.replace(/\.?$/, '.')} Read the rules again, then decide.`
              : 'This rule has changed meanwhile. Read it again, then decide.'
            : `Nothing was saved. ${message}`;
    }
    await load();
    setError(wrong);
    rest(); // A message can move the list too.
    setSending(false);
    return !wrong;
  }
  /** Sends what this row showed, so a rule that has changed since is refused. A vehicle that was not shown is not sent. */
  const confirm = (entry: RuleEntry) => {
    const { rule_id, version = 1, vehicle } = entry.rule;
    const seen = { expected_version: version, replaces: replacesOf(entry.rule), vehicle: projectsOf(entry) ? vehicle : null };
    return send([rule_id, 'confirm', seen], (idempotency_key) => api.confirmRule(rule_id, { ...seen, idempotency_key }), () => `Rule ${rule_id} applies from now on.`, seen.replaces !== null);
  };
  const withdraw = async ({ rule_id, version = 1 }: Rule) => {
    if (await send([rule_id, 'withdraw', version], (idempotency_key) => api.withdrawRule(rule_id, { expected_version: version, idempotency_key }), () => `Rule ${rule_id} is no longer in the list.`)) setAsked(null);
  };
  /** Records which version of the old rule the person has read. The proposal stays one until they confirm it. */
  const haveReadOld = (rule: Rule, old: Rule) => {
    const { rule_id, version = 1 } = rule;
    const fields = { ...changeable(rule), replaces: { rule_id: old.rule_id, version: old.version ?? 1 } };
    return send(
      [rule_id, version, fields.replaces],
      (idempotency_key) => api.changeRule(rule_id, { ...fields, expected_version: version, idempotency_key }),
      () => `You have read rule ${old.rule_id}, version ${old.version}. Now you can decide about rule ${rule_id}.`,
      true,
    );
  };
  async function save(next: Written, onlyProject: string | null) {
    const old = edited;
    if (!old) return;
    const fields = { check: null, ...next, parts: old === 'new' ? [] : old.parts, ...(old !== 'new' && replacesOf(old) && { replaces: replacesOf(old) }) };
    const saved = await (old === 'new'
      ? send(['new', fields, onlyProject], (idempotency_key) => api.addRule({ ...fields, ...(onlyProject && { only_project: onlyProject }), idempotency_key }), (rule) => `Added rule ${rule.rule_id}.`)
      : send(
          [old.rule_id, old.version, fields],
          (idempotency_key) => api.changeRule(old.rule_id, { ...fields, expected_version: old.version ?? 1, idempotency_key }),
          (rule) => `Saved rule ${rule.rule_id}, version ${rule.version}.`,
        ));
    if (saved) setEdited(null);
  }

  if (!list) return error ? <p className="form-error" role="alert">{error}</p> : null;
  const waiting = list.rules.filter(({ rule }) => rule.state === 'proposed');
  const row = (entry: RuleEntry) => {
    const { rule, local, recorded_at } = entry;
    const proposed = rule.state === 'proposed';
    const changing = edited !== null && edited !== 'new' && edited.rule_id === rule.rule_id;
    const unread = local && read[rule.rule_id] !== rule.version;
    const replaces = replacesOf(rule);
    const old = replaces && list.rules.find((each) => each.rule.rule_id === replaces.rule_id)?.rule;
    const outdated = proposed && replaces !== null && old?.version !== replaces.version;
    const by = list.rules.filter((each) => each.rule.state === 'active' && replacesOf(each.rule)?.rule_id === rule.rule_id);
    const haveRead = () => setRead((now) => ({ ...now, [rule.rule_id]: rule.version }));
    return (
      <li key={rule.rule_id}>
        <b>{rule.rule_id}</b>
        <div className={proposed ? 'proposed' : undefined}>
          <span>{rule.text}</span>
          {rule.check_text && <span className="muted">How to check: {rule.check_text}</span>}
          <span className="muted">
            {rule.check ? `The studio checks: ${checkInWords(rule.check)}.` : `Not checked by the studio: ${rule.unchecked}.`}
            {rule.limits_basis === 'proposed' && ' The limits are only proposed.'}
            {rule.parts && rule.parts.length > 0 && ` For: ${rule.parts.join(', ')}.`}
          </span>
          {projectsOf(entry) && <span className="replaces">Counts for {vehiclesOf(entry)}.</span>}
          {by.map((next) => (
            <span key={next.rule.rule_id}>
              Rule {next.rule.rule_id} counts instead {forParts(next.rule)}
              {projectsOf(next) && `, for ${vehiclesOf(next)}`}.
            </span>
          ))}
          {replaces && (
            <span className="replaces">
              {proposed ? 'This switches off' : 'Counts instead of'} rule {replaces.rule_id} {forParts(rule)}
              {projectsOf(entry) && `, for ${vehiclesOf(entry)}`}. {old ? `Rule ${replaces.rule_id} says: ${old.text}` : `Rule ${replaces.rule_id} is no longer in the list.`}
            </span>
          )}
          <span className="muted">
            {rule.decided_by === 'owner' ? 'Decided by the owner' : 'Decided by the team'}
            {local && `, kept on this computer, version ${rule.version}${recorded_at ? `, ${when(recorded_at)}` : ''}`}.
          </span>
          <History id={rule.rule_id} steps={entry.history ?? []} />
        </div>
        {local && !changing && !unread ? (
          <span className="actions">
            {proposed && !outdated && (
              <button className="primary" disabled={busy} onClick={() => void confirm(entry)}>
                Confirm<span className="sr"> rule {rule.rule_id}</span>
              </button>
            )}
            <button disabled={busy || edited !== null} onClick={() => setEdited(rule)}>
              Change<span className="sr"> rule {rule.rule_id}</span>
            </button>
            <button disabled={busy} onClick={() => setAsked(rule)}>
              {proposed ? 'Reject' : 'Withdraw'}
              <span className="sr"> rule {rule.rule_id}</span>
            </button>
          </span>
        ) : (
          <span />
        )}
        {proposed && !changing && !unread && (
          <p className="hint consequence">
            Once confirmed, it applies to {vehiclesOf(entry)} from now on.
            {replaces && ` If you withdraw it later, rule ${replaces.rule_id} applies again.`}
          </p>
        )}
        {outdated && !changing && !unread && old && (
          <div className="notice" role="group" aria-label={`Rule ${old.rule_id} has changed`}>
            <p className="warn">Rule {old.rule_id} has changed since this was proposed. Read what it says now before you decide.</p>
            <button disabled={busy} onClick={() => void haveReadOld(rule, old)}>
              I have read rule {old.rule_id}
            </button>
          </div>
        )}
        {unread && !changing && (
          <div className="notice" role="group" aria-label={`Rule ${rule.rule_id} is new`}>
            <p className="warn">{read[rule.rule_id] ? 'This rule has changed since you read it.' : 'This rule is new.'} Read it before you decide.</p>
            <button disabled={busy} onClick={haveRead}>
              I have read it<span className="sr">, rule {rule.rule_id}</span>
            </button>
          </div>
        )}
        {changing && edited.version !== rule.version && (
          <div className="notice" role="alert">
            <p className="warn">The rule above is newer than the one you started from. Read it before you save over it.</p>
            <button
              disabled={busy}
              onClick={() => {
                haveRead();
                setEdited(rule);
              }}
            >
              I have read it
            </button>
          </div>
        )}
        {changing && <RuleForm rule={edited} busy={busy || edited.version !== rule.version} onSave={save} onCancel={() => setEdited(null)} />}
        {asked?.rule_id === rule.rule_id && asked.version === rule.version && !unread && (
          <div className="notice" role="group" aria-label={`${proposed ? 'Reject' : 'Withdraw'} rule ${rule.rule_id}`}>
            <p className="warn">
              {proposed ? `Reject rule ${rule.rule_id}? It leaves this list and is not checked.` : `Withdraw rule ${rule.rule_id}? It is no longer checked or shown. Old reports keep it.${replaces ? ` Rule ${replaces.rule_id} applies again.` : ''}`}
            </p>
            <button disabled={busy} onClick={() => void withdraw(asked)}>
              {proposed ? 'Reject it' : 'Withdraw it'}
            </button>
            <button autoFocus disabled={busy} onClick={() => setAsked(null)}>
              Keep
            </button>
          </div>
        )}
      </li>
    );
  };
  return (
    <details
      className="rules"
      onToggle={(e) => {
        opened.current = e.currentTarget.open;
        setOpen(opened.current);
      }}
    >
      <summary>
        Build rules: {list.rules.length - waiting.length}
        {waiting.length > 0 && <span className="badge">{waiting.length} to decide</span>}
      </summary>
      {open && (
        <>
          <p className="hint">
            They say how a good vehicle is built. A check reports what does not meet them and never rejects a design. Rules that
            you add stay on this computer and hold for all projects, unless you choose one vehicle.
          </p>
          {error && <p className="form-error" role="alert">{error}</p>}
          {told && <p role="status">{told}</p>}
          {list.unreadable.length > 0 && <p className="warn">Cannot be read, and not used: {list.unreadable.join(', ')}.</p>}
          {waiting.length > 0 && (
            <section aria-label="Proposed rules">
              <h3>Proposed by an AI</h3>
              <p className="hint">A proposal is checked and marked as proposed. It becomes a rule only when you confirm it.</p>
              <ul>{waiting.map(row)}</ul>
            </section>
          )}
          <section aria-label="Rules">
            <h3>Rules</h3>
            {edited === 'new' ? (
              <RuleForm busy={busy} onSave={save} onCancel={() => setEdited(null)} />
            ) : (
              <button disabled={busy || edited !== null} onClick={() => setEdited('new')}>
                Add a rule
              </button>
            )}
            <ul>{list.rules.filter(({ rule }) => rule.state !== 'proposed').map(row)}</ul>
          </section>
        </>
      )}
    </details>
  );
}

/** What a change of a rule may carry. */
const changeable = ({ text, check_text, decided_by, check, unchecked, limits_basis, parts }: Rule) =>
  ({ text, check_text, decided_by, check, unchecked, limits_basis, parts });

type Written = Pick<Rule, 'text' | 'check_text' | 'decided_by' | 'check' | 'unchecked' | 'limits_basis'>;

function RuleForm({ rule, busy, onSave, onCancel }: {
  rule?: Rule;
  busy: boolean;
  onSave: (next: Written, onlyProject: string | null) => Promise<void>;
  onCancel: () => void;
}) {
  const [only, setOnly] = useState('');
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [unlisted, setUnlisted] = useState(false);
  useEffect(() => {
    if (rule) return; // The vehicle of a rule stays.
    let live = true;
    api.projects().then((some) => live && setProjects(some), () => live && setUnlisted(true));
    return () => {
      live = false;
    };
  }, [rule]);
  const [text, setText] = useState(rule?.text ?? '');
  const [how, setHow] = useState(rule?.check_text ?? '');
  const [by, setBy] = useState<Rule['decided_by']>(rule?.decided_by ?? 'owner');
  const [limits, setLimits] = useState(() => (rule?.check ? limitsOf(rule.check).map(([name, value]) => [name, String(value)] as const) : []));
  const [basis, setBasis] = useState(rule?.limits_basis ?? null);
  const numbers = limits.map(([name, typed]) => [name, parseMm(typed)] as const);
  /** Zero stays possible where the rule has it already, for example for parts that touch. */
  const valid = ([name, value]: readonly [string, number | null]) => value !== null && (value > 0 || (value === 0 && (rule?.check as Record<string, unknown> | null)?.[name] === 0));
  const ready = text.trim() !== '' && numbers.every(valid);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    void onSave({
      text: text.trim(),
      check_text: how.trim() || null,
      decided_by: by,
      check: rule?.check ? ({ ...rule.check, ...Object.fromEntries(numbers) } as Check) : null,
      unchecked: rule?.check ? null : (rule?.unchecked ?? PERSON),
      limits_basis: basis,
    }, only || null);
  }
  return (
    <form onSubmit={submit} aria-label={rule ? `Change rule ${rule.rule_id}` : 'New rule'}>
      <label>
        Rule
        <textarea rows={2} autoFocus aria-label="Rule" value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <label>
        How to check it
        <input value={how} autoComplete="off" onChange={(e) => setHow(e.target.value)} />
      </label>
      {limits.map(([name, typed], i) => (
        <label key={name}>
          Limit: {LIMITS[name][0]} ({LIMITS[name][1]})
          <input
            inputMode="decimal"
            autoComplete="off"
            value={typed}
            aria-invalid={!valid(numbers[i])}
            onChange={(e) => setLimits(limits.map((each, j) => (j === i ? [name, e.target.value] : each)))}
          />
        </label>
      ))}
      {basis && (
        <label>
          These limits are
          <select value={basis} onChange={(e) => setBasis(e.target.value as typeof basis)}>
            <option value="decided">decided</option>
            <option value="proposed">only proposed</option>
          </select>
        </label>
      )}
      {!rule && (
        <label>
          Counts for
          <select value={only} onChange={(e) => setOnly(e.target.value)}>
            <option value="">all vehicles</option>
            {projects.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                only the vehicle of “{p.name}”
              </option>
            ))}
          </select>
          {unlisted && <span className="hint">The list of projects could not be read. Only “all vehicles” can be chosen.</span>}
        </label>
      )}
      <label>
        Decided by
        <select value={by} onChange={(e) => setBy(e.target.value as typeof by)}>
          <option value="owner">the owner</option>
          <option value="team">the team</option>
        </select>
      </label>
      {!rule?.check && <p className="hint">The studio does not measure this rule. Reports list it for a person to look at.</p>}
      <div className="field-row">
        <button className="primary" disabled={!ready || busy}>
          {rule ? 'Save change' : 'Save rule'}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
