// What a finished build does about each build rule. It reports, and never rejects a design.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, jobBody, type ApiError, type Full, type JobData } from './api';
import { useRest } from './BuildRules';
import { Mark } from './Jobs';
import type { Compare } from './BuildPanel';
import type { AcceptDeviation, BuildRulesReport, Deviation, NumberedFinding, OpenPlace, Places as Found, Rule, RuleEntry, RuleFinding, RuleSummary } from './contracts.gen';
import type { Shapes } from './exported';
import { number, vector } from './model';
import { asSentence, heldBackBy, lostParts, named, progressOf, type LostPart, type Report as BuildReport, type RulesUsed } from './useBuild';
import { sendJob } from './useJobs';
import type { ProjectState } from './useProject';

const CHECK = 'build-rules-check';
const LISTED = 200;
const ALL = 6000; // As many places as a rule can have in a report.
const STATUS = { met: 'Met', not_met: 'Not met', not_checked: 'Not checked' } as const;
const AROUND_MM = 150; // How much of the vehicle a mark shows around a place.
const MARKS = 1_000_000; // Above the numbers that the quality concerns use for their marks.
const active = (job: JobData) => job.status === 'queued' || job.status === 'running';
const UNIT = { mm: ' mm', mm3: ' mm³', degrees: '°', percent: ' %' } as const;
const size = (value: number, unit: RuleFinding['unit']) => `${number(value, 2)}${unit ? UNIT[unit] : ''}`;

type Places = Full<Found>;
/** The planned places of a rule, by how far they were measured. null: the rule is not about places, or the report is older. */
const seenOf = (rule: RuleSummary) => (rule.places as Places | null | undefined) ?? null;
const openIn = (places: Places) => places.partly.length + places.not_measured.length;
/** Some of its places were measured, but not all. Nobody may read that as met. */
const isPartly = (rule: RuleSummary) => {
  const places = seenOf(rule);
  return rule.status === 'not_checked' && places !== null && places.measured.length + places.partly.length > 0;
};
/** What the reasons of a rule are about. Those of a broken rule can say what is wrong or what was not checked. */
const headOf = (rule: RuleSummary) => {
  if (rule.status === 'not_met') return `Not met: ${rule.not_met}${rule.not_checked ? `. Not checked: ${rule.not_checked}` : ''}`;
  return isPartly(rule) ? 'Not all checked' : 'Not checked';
};
const HELD = 'Not checked, because a part is missing';
export function placesInWords({ measured, partly, not_measured }: Places): string {
  const rest = [partly.length && `${partly.length} only partly`, not_measured.length && `${not_measured.length} not`].filter(Boolean);
  return [`${measured.length} ${measured.length === 1 ? 'place' : 'places'} measured`, ...rest].join(', ');
}

/** How large a deviation is, in one sentence. */
export function sizeOf({ value, limit, unit, worse }: RuleFinding): string {
  if (value == null) return '';
  if (limit == null) return `Measured: ${size(value, unit)}.`;
  const past = worse === 'lower' ? limit - value : value - limit;
  const by = past > 0 ? `${size(past, unit)} ${worse === 'lower' ? 'too little' : 'too much'}. ` : '';
  return `${by}Measured: ${size(value, unit)}, limit: ${size(limit, unit)}.`;
}
/** Places and parts have names such as front-door. */
const whereOf = ({ place, parts }: Pick<RuleFinding, 'place' | 'parts'>) => {
  const words = [place, parts?.join(' and ')].filter(Boolean).join(', ').replace(/[-_.]/g, ' ');
  return words && words[0].toUpperCase() + words.slice(1);
};
/** The reason of a finding, for a reader who does not know how the check works. */
const reasonOf = (words: string) =>
  /^The build states no [a-z_ -]+\.?$/.test(words) ? 'The app does not know yet where this is on the car.' : words.replace(/\.?$/, '.');
/** Whether a deviation is about this finding of this rule. */
const isAbout = (d: Deviation, rule: RuleSummary, f: RuleFinding) =>
  d.rule_id === rule.rule_id &&
  d.rule_version === rule.version &&
  (d.place ?? null) === (f.place ?? null) &&
  (d.value ?? null) === (f.value ?? null) &&
  String(d.at_mm ?? '') === String(f.at_mm ?? '') &&
  [...(d.parts ?? [])].sort().join() === [...(f.parts ?? [])].sort().join() &&
  (f.value != null || (d.words ?? null) === (f.reason ?? null));
const message = (e: unknown) => (e as ApiError).message.replace(/\.?$/, '.');

/** What a rule says first, without the notes in brackets, for a list that names many rules. */
const nameOf = ({ text, rule_id }: Pick<RuleSummary, 'text' | 'rule_id'>) => `${text.replace(/\s*\([^)]*\)/g, '').split(/\.(?:\s|$)/)[0]} (${rule_id})`;
/** Why nobody can say that a rule holds for the whole vehicle. */
const becauseOf = (parts: LostPart[], partly: boolean) => `Not ${partly ? 'fully ' : ''}checked, because ${parts.length === 1 ? 'this part is' : 'these parts are'} missing: ${named(parts.map((p) => p.title))}`;

export function RulesReport({ state, built, build, jobs, reload, shapes, compare, onHeld }: {
  state: ProjectState;
  /** The finished build, and what it says. */
  built: JobData;
  build: BuildReport;
  /** Gets the names of the rules that could not be checked because a part is missing. It must stay the same function. */
  onHeld: (rules: string[]) => void;
  jobs: JobData[];
  reload: () => void;
  /** The parts of this build, while the view shows it. */
  shapes: Shapes | null;
  compare: Compare;
}) {
  const { project_id, revision } = state.latest!.project;
  const [available, setAvailable] = useState<{ yes: boolean; missing?: string | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef<string | null>(null);
  useEffect(() => {
    let live = true;
    api.capabilities().then(
      ({ job_types }) => {
        const type = job_types.find((t) => t.name === CHECK);
        if (live && type) setAvailable({ yes: type.available, missing: type.missing });
      },
      () => {}, // The panel above says that the service does not answer.
    );
    return () => {
      live = false;
    };
  }, []);
  const checks = jobs.filter((job) => job.job_type === CHECK && job.params.build_job_id === built.job_id);
  const last = checks[0];
  const done = checks.find((job) => job.status === 'succeeded');

  async function start() {
    setBusy(true);
    setError('');
    const answer = await sendJob(state, pending.current ?? jobBody(project_id, revision, CHECK, JSON.stringify({ build_job_id: built.job_id })));
    pending.current = answer.pending ?? null;
    if (!answer.job) setError(answer.pending ? `${answer.error} The check may or may not have started. Press again: it cannot start twice.` : answer.error);
    reload();
    setBusy(false);
  }
  const running = last && active(last);
  return (
    <section aria-label="Build rules" className="build-more rule-report">
      <h4>Build rules</h4>
      <RulesUsedBy rules={build.rules} />
      {/* An older service checks no rules. */}
      {(available || last) && (
        <div className="build-head">
          {running ? (
            <span role="status">{last.status === 'queued' ? 'Waiting to check' : progressOf(last, 'Checking')}</span>
          ) : (
            <button disabled={busy || !available?.yes} onClick={() => void start()}>
              {done ? 'Check again' : 'Check the build rules'}
            </button>
          )}
          {available && !available.yes && <span className="hint">This computer cannot check them. {available.missing}</span>}
          {!done && !running && <span className="hint">Compares the finished parts with the rules of how vehicles are built. It changes nothing.</span>}
        </div>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      {last?.status === 'failed' && <p className="warn">The last check did not finish. {last.error?.message}</p>}
      {done && <Report key={done.job_id} job={done} build={build} projectId={project_id} shapes={shapes} compare={compare} onHeld={onHeld} />}
    </section>
  );
}

/** The service gives such a number to each rule that was added on this computer. */
const OWN = /^L/;
/** The generator says this of a rule that it does not read. Any other reason is shown as it is. */
const LATER = /only a check of the finished vehicle can tell/i;

/**
 * Which build rules shaped the build. Most cannot do that: they say how the finished car must be, which only a check can
 * tell. What the build does not say, or what cannot be read, never looks like "none".
 */
function RulesUsedBy({ rules: { used, notFollowed, damaged, notShown } }: { rules: RulesUsed }) {
  /** The rules as they are now. null: not read yet, or not readable. Then only their numbers are known. */
  const [book, setBook] = useState<RuleEntry[] | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(
    () => api.buildRules().then(({ rules }) => (setBook(rules), setError('')), (e: unknown) => setError(message(e))),
    [],
  );
  useEffect(() => void load(), [load]);
  const find = (id: string) => book?.find((each) => each.rule.rule_id === id);
  /** The text of another version could say something else, so it is not shown for this one. */
  const name = ({ rule: id, version }: Named) => {
    if (!book) return `Rule ${id}`;
    const now = find(id)?.rule;
    if (!now) return `Rule ${id}, which is no longer in the list`;
    if (version !== null && now.version !== version) return `Rule ${id}, version ${version}, which has changed since`;
    return OWN.test(id) ? `${now.text.replace(/\.$/, '')} (${id})` : nameOf(now); // What a person wrote is never cut.
  };
  const others = notFollowed ?? [];
  /** Somebody added these here, so they want to know when one had no effect, whatever the reason. */
  const own = others.filter(({ rule }) => OWN.test(rule));
  const isLater = ({ reason }: { reason: string | null }) => reason !== null && LATER.test(reason);
  const later = others.filter((each) => !own.includes(each) && isLater(each));
  const rest = others.filter((each) => !own.includes(each) && !isLater(each));
  /** A rule in plain words has no measurement, so the check cannot tell either. */
  const reasonFor = (each: (typeof others)[number]) => {
    const now = find(each.rule)?.rule;
    if (!isLater(each)) return asSentence(each.reason ?? 'The build gives no reason');
    if (!now || (each.version !== null && now.version !== each.version)) return 'The build does not read this rule.';
    return now.check ? 'The build does not read this rule. Only a check can look at it.' : 'Nothing measures this rule. A person has to look.';
  };
  const list = (label: string, some: Named[]) => (
    <ul aria-label={label}>
      {some.map((each) => (
        <li key={each.rule}>{name(each)}</li>
      ))}
    </ul>
  );
  return (
    <>
      {error && (
        <p className="warn">
          The list of rules could not be read, so only their numbers are shown. {error}{' '}
          <button className="link" onClick={() => void load()}>
            Read the rules again
          </button>
        </p>
      )}
      {!used ? (
        <p className="hint">This build does not say which build rules shaped it.</p>
      ) : used.length ? (
        <>
          <p>{used.length === 1 ? 'This rule' : 'These rules'} shaped the build. Whether the finished car meets {used.length === 1 ? 'it' : 'them'}, only a check can tell.</p>
          {list('Rules that shaped this build', used)}
        </>
      ) : (
        <p>{notShown ? 'No rule that can be named here shaped this build.' : 'No rule shaped this build.'}</p>
      )}
      {own.length > 0 && (
        <>
          <p className="warn">{own.length === 1 ? 'A rule that was added on this computer' : 'Rules that were added on this computer'} did not shape the build:</p>
          <ul aria-label="Your rules that did not shape this build">
            {own.map((each) => (
              <li key={each.rule}>
                {name(each)}: {reasonFor(each)}
              </li>
            ))}
          </ul>
        </>
      )}
      {damaged > 0 && (
        <p className="warn">
          {damaged === 1 ? '1 build rule was damaged, so this build did not get it.' : `${damaged} build rules were damaged, so this build did not get them.`}
        </p>
      )}
      {notShown > 0 && <p className="warn">What this build says about {notShown === 1 ? '1 more rule' : `${notShown} more rules`} cannot be shown.</p>}
      {used && !notFollowed && <p className="hint">The build says nothing about the other rules.</p>}
      {later.length > 0 && (
        <details>
          <summary>
            {later.length} {later.length === 1 ? 'rule is' : 'rules are'} for the finished car. Only a check can look at {later.length === 1 ? 'it' : 'them'}.
          </summary>
          {list('Rules for the finished car', later)}
        </details>
      )}
      {rest.length > 0 && (
        <details>
          <summary>
            {rest.length} {rest.length === 1 ? 'rule' : 'rules'} did not shape this build for another reason
          </summary>
          <ul aria-label="Rules with another reason">
            {rest.map((each) => (
              <li key={each.rule}>
                {name(each)}: {asSentence(each.reason ?? 'The build gives no reason')}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
type Named = { rule: string; version: number | null };

function Report({ job, build, projectId, shapes, compare, onHeld }: {
  job: JobData;
  build: BuildReport;
  projectId: string;
  shapes: Shapes | null;
  compare: Compare;
  onHeld: (rules: string[]) => void;
}) {
  /** The rules as they are now, which say what parts each is about. null: they could not be read. */
  const [book, setBook] = useState<Rule[] | null>(null);
  const [report, setReport] = useState<BuildRulesReport | null>(null);
  const [deviations, setDeviations] = useState<Deviation[]>([]);
  const [unreadable, setUnreadable] = useState<string[]>([]);
  /** Which accepted deviations the report counted, by rule. */
  const [counted, setCounted] = useState<Record<string, string[]>>({});
  const [error, setError] = useState('');
  const [resting, pause] = useRest();
  const load = useCallback(async () => {
    try {
      const [next, accepted] = await Promise.all([api.rulesReport(job.job_id), api.deviations(projectId)]);
      const rules = await api.buildRules().catch(() => null);
      const some = next.rules.filter((r) => r.accepted > 0);
      const found = await Promise.all(some.map((r) => api.ruleFindings(job.job_id, r.rule_id, ALL)));
      setCounted(Object.fromEntries(some.map((r, i) => [r.rule_id, found[i].findings.flatMap(({ finding }) => finding.accepted?.deviation_id ?? [])])));
      setBook(rules && rules.rules.map((r) => r.rule));
      setReport(next);
      setDeviations(accepted.deviations);
      setUnreadable(accepted.unreadable);
      setError('');
    } catch (e) {
      setError(`The report could not be read. ${message(e)}`);
    }
    pause();
  }, [job.job_id, projectId, pause]);
  useEffect(() => void load(), [load]);
  const absent = report ? lostParts(build, report.missing ?? []) : [];
  const heldBack = (r: RuleSummary) => heldBackBy(absent, r, book?.find((each) => each.rule_id === r.rule_id) ?? null);
  const inForce = deviations.filter((d) => d.state === 'active');
  const holds = (id: string) => inForce.some((d) => d.deviation_id === id);
  const settled = (r: RuleSummary) =>
    r.status === 'not_met' && r.accepted === r.not_met && r.not_checked === 0 && (counted[r.rule_id] ?? []).every(holds);
  /** A rule that is broken stays so. Every other one that needs a missing part counts as not checked, also if it was met. */
  const isHeld = (r: RuleSummary) => (r.status !== 'not_met' || settled(r)) && heldBack(r).length > 0;
  const held = (report?.rules ?? []).filter(isHeld);
  const heldNames = held.map(nameOf).join('\n');
  useEffect(() => onHeld(heldNames ? heldNames.split('\n') : []), [heldNames, onHeld]);
  if (error && !report) {
    return (
      <p className="form-error" role="alert">
        {error}{' '}
        <button className="link" onClick={() => void load()}>
          Try again
        </button>
      </p>
    );
  }
  if (!report) return <p className="muted">Reading the report</p>;
  // One that was partly measured stays where its places are counted, and names the missing part there.
  const alone = held.filter((r) => !isPartly(r));
  const rest = report.rules.filter((r) => !alone.includes(r));
  const groups: [string, RuleSummary[]][] = [
    [HELD, alone],
    ['Not met', rest.filter((r) => r.status === 'not_met' && !settled(r))],
    ['Only partly checked', rest.filter(isPartly)],
    ['Not checked', rest.filter((r) => r.status === 'not_checked' && !isPartly(r))],
    ['Not met, but accepted', rest.filter(settled)],
    ['Met', rest.filter((r) => r.status === 'met')],
  ];
  const waiting = deviations.filter((d) => d.state === 'proposed');
  const { places, open_places: open, parts } = report as Full<BuildRulesReport>;
  /** The first part is the one that the place is about. People know it by its role, such as front door. */
  const about = (place: OpenPlace) => {
    const name = place.parts?.[0];
    return name && ([...parts, ...absent].find((each) => each.name === name)?.role ?? name);
  };
  const planned = places ? places.measured.length + openIn(places) : 0;
  const lost = [...new Set([...report.unreadable, ...unreadable])];
  return (
    <>
      {absent.length > 0 && (
        <section aria-label="Parts that were not built" className="build-more">
          <h5>Parts that were not built ({absent.length})</h5>
          <ul className="findings">
            {absent.map((part) => (
              <li key={part.name}>
                <span>
                  <Mark kind="error">{`${part.title} is missing.`}</Mark> {asSentence(part.reason)}
                </span>
              </li>
            ))}
          </ul>
          {held.length > 0 && (
            <p>
              {held.length} {held.length === 1 ? 'rule' : 'rules'} could not be checked, or not fully, because of this. No such rule counts as met.
            </p>
          )}
        </section>
      )}
      {places && openIn(places) > 0 && (
        <p className="warn">
          Not all places were measured: {openIn(places)} of {planned} {openIn(places) === 1 ? 'is' : 'are'} open.
        </p>
      )}
      {!places && <p className="hint">This report does not say how many places were measured{!absent.length && ', or whether a planned part was not built'}.</p>}
      <p>
        {groups.filter(([, some]) => some.length).map(([name, some]) => `${name}: ${some.length}`).join('. ')}. A rule that is not met does not stop
        anything. You decide what to do about it.
      </p>
      {error && <p className="form-error" role="alert">{error}</p>}
      {open.length > 0 && (
        <section aria-label="Places still to measure" className="build-more">
          <details>
            <summary>Places still to measure ({open.length})</summary>
            <ul className="findings">
              {open.map((place) => (
                <li key={place.name}>
                  <span>
                    <b>{whereOf({ place: about(place) || place.name })}.</b>{' '}
                    {places?.partly.includes(place.name) ? 'Only partly measured' : 'Not measured'}. {reasonOf(place.reason)}
                    {about(place) && <span className="muted"> {whereOf({ place: place.name })}.</span>}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}
      {lost.length > 0 && <p className="warn">Cannot be read, and not used: {lost.join(', ')}.</p>}
      {waiting.length > 0 && <Accepted name="An AI proposes to accept" list={waiting} projectId={projectId} resting={resting} reload={load} />}
      {groups.map(
        ([name, some], group) =>
          some.length > 0 && (
            <section key={name} aria-label={name} className="build-more">
              <h5>
                {name} ({some.length})
              </h5>
              <ul>
                {some.map((rule) => (
                  <RuleLine
                    key={rule.rule_id}
                    {...{ job, rule, projectId, shapes, compare, deviations }}
                    first={group === 1}
                    held={held.includes(rule) ? heldBack(rule) : []}
                    marks={MARKS + report.rules.indexOf(rule) * 10_000}
                    reload={load}
                  />
                ))}
              </ul>
            </section>
          ),
      )}
      {inForce.length > 0 && <Accepted name="Accepted for this vehicle" list={inForce} projectId={projectId} resting={resting} reload={load} />}
    </>
  );
}

type LineProps = {
  job: JobData;
  rule: RuleSummary;
  projectId: string;
  shapes: Shapes | null;
  compare: Compare;
  deviations: Deviation[];
  /** Open from the start. */
  first: boolean;
  /** The missing parts that keep it from being checked. */
  held: LostPart[];
  marks: number;
  reload: () => Promise<void>;
};
function RuleLine({ job, rule, projectId, shapes, compare, deviations, first, held, marks, reload }: LineProps) {
  const [open, setOpen] = useState(first);
  const [found, setFound] = useState<{ findings: NumberedFinding[]; more: number } | null>(null);
  const [error, setError] = useState('');
  const [asked, setAsked] = useState<number | null>(null);
  const places = seenOf(rule);
  const { replaces, reasons } = rule as Full<RuleSummary>;
  useEffect(() => {
    if (!open || found || error) return;
    let live = true;
    api.ruleFindings(job.job_id, rule.rule_id, LISTED).then(
      ({ findings, not_listed }) => live && setFound({ findings, more: not_listed }),
      (e) => live && setError(message(e)),
    );
    return () => {
      live = false;
    };
  }, [open, found, error, job.job_id, rule.rule_id]);
  return (
    <li>
      <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          {rule.text}{' '}
          <span className="muted">
            {rule.rule_id}
            {replaces && `, instead of rule ${replaces.rule_id}`}
            {rule.proposed && ', only proposed by an AI'}
            {rule.limits_basis === 'proposed' && ', limits only proposed'}
          </span>
          {places && places.measured.length + openIn(places) > 0 && <span className="why">{placesInWords(places)}.</span>}
          {held.length > 0 && <span className="why">{becauseOf(held, isPartly(rule))}.{rule.status === 'met' && ' What was built meets it.'}</span>}
          {!open && (!held.length || isPartly(rule)) && reasons.length > 0 && <span className="why">{headOf(rule)}. {reasons.map(reasonOf).join(' ')}</span>}
        </summary>
        {error && (
          <p className="form-error" role="alert">
            The places could not be read. {error}{' '}
            <button className="link" onClick={() => setError('')}>
              Try again
            </button>
          </p>
        )}
        <ul className="findings">
          {found?.findings.map(({ number: n, finding: f }) => {
            const box = f.at_mm ? [...f.at_mm.map((v) => v - AROUND_MM), ...f.at_mm.map((v) => v + AROUND_MM)] : null;
            const part = f.parts?.find((name) => shapes?.has(name)) ?? null;
            const own = deviations.find((d) => d.state !== 'withdrawn' && isAbout(d, rule, f));
            const words = whereOf(f);
            const holds = deviations.some((d) => d.deviation_id === f.accepted?.deviation_id && d.state === 'active');
            return (
              <li key={n}>
                <span>
                  {STATUS[f.status]}. {words && <b>{words}. </b>}
                  {sizeOf(f)} {f.reason && `${reasonOf(f.reason)} `}
                  {f.at_mm && <span className="muted">At {vector(f.at_mm, 0)} mm. </span>}
                  {f.spacing_mm != null && <span className="muted">Holes smaller than {number(f.spacing_mm)} mm can be missed. </span>}
                </span>
                {shapes && (box || part) && f.status !== 'met' && (
                  <button className="link" onClick={() => compare.goTo(marks + n, null, box, part)}>
                    Show the place<span className="sr"> {n + 1} of rule {rule.rule_id}</span>
                  </button>
                )}
                {shapes && compare.marked === marks + n && (
                  <button className="link" onClick={compare.unmark}>
                    Remove the mark
                  </button>
                )}
                {f.status === 'not_met' &&
                  (f.accepted && holds ? (
                    <span className="muted">Accepted: {f.accepted.reason.replace(/\.?$/, '.')}</span>
                  ) : own?.state === 'active' ? (
                    <span className="muted">Accepted: {own.reason.replace(/\.?$/, '.')} The next check counts it.</span>
                  ) : own ? (
                    <span className="muted">An AI proposes to accept this. Decide above.</span>
                  ) : (
                    asked !== n && (
                      <button className="link" onClick={() => setAsked(n)}>
                        Accept for this vehicle<span className="sr"> at place {n + 1} of rule {rule.rule_id}</span>
                      </button>
                    )
                  ))}
                {f.accepted && !holds && !own && <span className="muted">It was accepted when this was checked, but is no longer. </span>}
                {asked === n && !own && (
                  <Accept
                    projectId={projectId}
                    finding={{ job_id: job.job_id, rule_id: rule.rule_id, rule_version: rule.version, finding: n }}
                    onDone={async () => {
                      await reload();
                      setAsked(null);
                    }}
                    onCancel={() => setAsked(null)}
                  />
                )}
              </li>
            );
          })}
        </ul>
        {open && !found && !error && <p className="muted">Reading the places</p>}
        {found && found.more > 0 && <p className="hint">{found.more} more are not listed.</p>}
      </details>
    </li>
  );
}

function Accept({ projectId, finding, onDone, onCancel }: {
  projectId: string;
  finding: Pick<AcceptDeviation, 'job_id' | 'rule_id' | 'rule_version' | 'finding'>;
  onDone: () => Promise<void>;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState('');
  const [by, setBy] = useState<AcceptDeviation['decided_by']>('owner');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  /** What was sent without an answer. It is sent again unchanged, so nothing is accepted twice. */
  const [unanswered, setUnanswered] = useState<AcceptDeviation | null>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || (!unanswered && !reason.trim())) return;
    const change = unanswered ?? { ...finding, reason: reason.trim(), decided_by: by, deviation_id: crypto.randomUUID(), idempotency_key: crypto.randomUUID() };
    setBusy(true);
    setError('');
    try {
      await api.acceptDeviation(projectId, change);
      setUnanswered(null);
      await onDone();
    } catch (e) {
      const lost = (e as ApiError).status === 0;
      setUnanswered(lost ? change : null);
      setError(lost ? `No answer arrived. ${message(e)}` : `Nothing was saved. ${message(e)}`);
    }
    setBusy(false);
  }
  return (
    <form onSubmit={submit} aria-label="Accept a deviation">
      <label>
        Why is it fine for this vehicle?
        <input value={reason} autoFocus autoComplete="off" maxLength={2000} disabled={unanswered !== null} onChange={(e) => setReason(e.target.value)} />
      </label>
      <label>
        Decided by
        <select value={by} disabled={unanswered !== null} onChange={(e) => setBy(e.target.value as typeof by)}>
          <option value="owner">the owner</option>
          <option value="team">the team</option>
        </select>
      </label>
      <button className="primary" disabled={busy || (!unanswered && !reason.trim())}>
        {unanswered ? 'Check again' : 'Accept'}
      </button>
      <button type="button" disabled={busy} onClick={onCancel}>
        Cancel
      </button>
      <p className="hint">It holds for this place and this size. If a later build is worse, or the rule changes, it is reported again.</p>
      {error && <p className="form-error" role="alert">{error}</p>}
    </form>
  );
}

function Accepted({ name, list, projectId, resting, reload }: {
  name: string;
  list: Deviation[];
  projectId: string;
  /** The entries have just moved. */
  resting: boolean;
  reload: () => Promise<void>;
}) {
  const [sending, setSending] = useState(false);
  const busy = sending || resting;
  /** The versions as the person first saw them. Nobody decides about another one before they have read it. */
  const [read, setRead] = useState(() => Object.fromEntries(list.map((d) => [d.deviation_id, d.version])));
  const [error, setError] = useState('');
  const keys = useRef(new Map<string, string>());
  async function settle({ deviation_id, version = 1 }: Deviation, to: 'active' | 'withdrawn') {
    const content = [deviation_id, version, to].join();
    const key = keys.current.get(content) ?? crypto.randomUUID();
    keys.current.set(content, key);
    setSending(true);
    setError('');
    try {
      await api.settleDeviation(projectId, deviation_id, { expected_version: version, idempotency_key: key, state: to });
    } catch (e) {
      setError((e as ApiError).code === 'stale_version' ? 'This entry has changed meanwhile. Read it again, then decide.' : `It was not saved. ${message(e)}`);
    }
    await reload();
    setSending(false);
  }
  const unread = (d: Deviation) => d.state === 'proposed' && read[d.deviation_id] !== d.version;
  return (
    <section aria-label={name} className="build-more">
      <h5>
        {name} ({list.length})
      </h5>
      {error && <p className="form-error" role="alert">{error}</p>}
      <ul className="findings">
        {list.map((d) => (
          <li key={d.deviation_id}>
            <span>
              <b>
                Rule {d.rule_id}
                {whereOf(d) && `. ${whereOf(d)}`}.
              </b>{' '}
              {d.value != null && `Measured: ${number(d.value, 2)}. `}
              {d.words && `${d.words.replace(/\.?$/, '.')} `}
              Reason: {d.reason.replace(/\.?$/, '.')} <span className="muted">{d.decided_by === 'owner' ? 'Decided by the owner' : 'Decided by the team'}, {d.on}.</span>
            </span>
            {unread(d) && (
              <>
                <span className="warn">{read[d.deviation_id] ? 'This has changed since you read it.' : 'This is new.'} Read it before you decide.</span>
                <button disabled={busy} onClick={() => setRead((now) => ({ ...now, [d.deviation_id]: d.version }))}>
                  I have read it<span className="sr">, for rule {d.rule_id}</span>
                </button>
              </>
            )}
            {d.state === 'proposed' && !unread(d) && (
              <button disabled={busy} onClick={() => void settle(d, 'active')}>
                Confirm<span className="sr"> for rule {d.rule_id}</span>
              </button>
            )}
            {!unread(d) && (
              <button disabled={busy} onClick={() => void settle(d, 'withdrawn')}>
                {d.state === 'proposed' ? 'Reject' : 'Withdraw'}
                <span className="sr"> for rule {d.rule_id}</span>
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
