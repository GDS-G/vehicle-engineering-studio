// A vehicle build: what a saved revision lacks, starting the job, and the result in the view.
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, jobBody, type ApiError, type AssemblyData, type JobData, type JobType } from './api';
import { readBuild, type Shapes } from './exported';
import { EMPTY } from './model';
import { sendJob } from './useJobs';
import type { MissingPart, Rule, RuleSummary } from './contracts.gen';
import type { ProjectState } from './useProject';

export const BUILD = 'vehicle-build';

export type Result = 'pass' | 'incomplete' | 'fail';
/** Something the person should know. field leads to the input that solves it. */
export type Item = { sentence: string; part: string | null; field: string | null };
export type Check = Item & { result: 'pass' | 'fail' | 'not_measured'; numbers: string };
export type BuiltPart = {
  name: string;
  title: string;
  /** null when the report does not say. */
  built: boolean | null;
  /** null when the report does not say. */
  result: Result | null;
  message: string | null;
  step: string | null;
  depth: string | null;
  checks: Check[];
  /** How many of its checks a shortened report leaves out. */
  more: number;
};
export type ViewMatch = {
  view: string;
  /** The ID of the outline that was compared. */
  outline: string | null;
  average: number | null;
  largest: number | null;
  overlap: number | null;
  places: number | null;
  notMeasured: number | null;
};
/** Something for the person to look at. It never changes whether a build passed. */
export type Concern = {
  /** Its place in the report. The report does not promise that its own IDs differ. */
  id: number;
  /** unclear: built with an assumption. design: a flaw found in the design itself. */
  kind: 'unclear' | 'design';
  title: string;
  part: string | null;
  field: string | null;
  unclear: string | null;
  assumed: string | null;
  settle: string | null;
  /** How large it is, with its unit. */
  value: string | null;
  view: (typeof SIDES)[number] | null;
  /** Two corners of the place, in millimetres in the project. */
  box: number[] | null;
  /** The picture it is about, when the report names one. */
  sha256: string | null;
  /** Left, top, right and bottom in that picture. */
  pixels: number[] | null;
};
export const SIDES = ['side', 'plan', 'front', 'rear'] as const;
const LISTS = ['missing', 'conflicts', 'left_out', 'assumptions', 'changed'] as const;
export type Lists = Record<(typeof LISTS)[number], Item[]>;
/** What a build says about the build rules. A list is null if the build does not have it, which is not the same as empty. */
type RuleNote = { rule: string; version: number | null; reason: string | null };
export type RulesUsed = {
  used: RuleNote[] | null;
  notFollowed: RuleNote[] | null;
  /** Rules that were damaged, so the build did not get them. */
  damaged: number;
  /** Entries of the lists that cannot be shown here: they cannot be read, or the report was shortened. */
  notShown: number;
};
export type Report = { result: Result | null; parts: BuiltPart[]; checks: Check[]; lists: Lists; shortened: Record<string, number>; concerns: Concern[]; views: ViewMatch[]; files: Record<string, string>; rules: RulesUsed };

// The report comes from a generator with its own version, so nothing in it is taken for granted.
type Loose = Record<string, unknown>;
const record = (value: unknown): Loose => (value && typeof value === 'object' && !Array.isArray(value) ? (value as Loose) : {});
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const text = (value: unknown): string | null => (typeof value === 'string' && value ? value : null);
const count = (value: unknown): number | null => (typeof value === 'number' && Number.isFinite(value) ? value : null);
const short = (value: number) => String(Number(value.toFixed(2)));

/** Something that is there but cannot be read stays as an entry, so it counts as unknown and is not lost. */
const rows = (value: unknown): unknown[] => (Array.isArray(value) ? value : value == null ? [] : [value]);

function readItem(value: unknown): Item {
  const { sentence, code, check, part, field } = record(value);
  const words = text(value) ?? text(sentence) ?? text(check) ?? text(code) ?? 'An entry without a description';
  return { sentence: words, part: text(part), field: text(field) ?? (code === 'no_specification' ? 'length_mm' : null) };
}
/** The generator says what counts for several parts once for each of them. Once is enough. */
function items(value: unknown): Item[] {
  const found = new Map<string, Item>();
  for (const item of rows(value).map(readItem)) {
    const key = JSON.stringify([item.sentence, item.field]);
    const same = found.get(key);
    if (!same) found.set(key, item);
    else if (item.part && !same.part?.split(', ').includes(item.part)) same.part = [same.part, item.part].filter(Boolean).join(', ');
  }
  return [...found.values()];
}
function readLists(from: Loose): Lists {
  const lists = Object.fromEntries(LISTS.map((name) => [name, items(from[name])])) as Lists;
  // The generator names most of what it leaves out as missing as well. Once is enough.
  const said = new Set(lists.missing.map((i) => `${i.part}: ${i.sentence}`));
  return { ...lists, left_out: lists.left_out.filter((i) => !said.has(`${i.part}: ${i.sentence}`)) };
}

function readCheck(value: unknown): Check {
  const { result, measured, expected, tolerance, at_least, unit } = record(value);
  const [is, wanted, off, least] = [measured, expected, tolerance, at_least].map(count);
  const words = [
    is !== null && short(is),
    wanted !== null && `expected ${short(wanted)}${off !== null ? ` ± ${short(off)}` : ''}`,
    least !== null && `at least ${short(least)}`,
  ].filter(Boolean);
  return {
    ...readItem(value),
    // A result this window does not know must never look like a passed check.
    result: result === 'pass' || result === 'fail' ? result : 'not_measured',
    numbers: words.length ? `${words.join(', ')}${text(unit) ? ` ${unit}` : ''}` : '',
  };
}
export function readConcern(value: unknown, index: number): Concern {
  const { sentence, part, field } = readItem(value);
  const { kind, title, unclear, assumed, settle, value: size, view, box_mm, picture } = record(value);
  const { amount, unit } = record(size);
  const box = list(box_mm).map(count);
  const placed = box.length === 6 && box.every((v, i) => v !== null && (i < 3 || v >= box[i - 3]!));
  const { sha256, box_px } = record(picture);
  const pixels = list(box_px).map(count);
  const cut = pixels.length === 4 && pixels.every((v, i) => v !== null && (i < 2 || v >= pixels[i - 2]!));
  return {
    id: index,
    kind: kind === 'design' ? kind : 'unclear',
    ...{ title: text(title) ?? sentence, part, field },
    ...{ unclear: text(unclear), assumed: text(assumed), settle: text(settle) },
    value: count(amount) === null ? null : `${short(amount as number)}${text(unit) ? ` ${unit}` : ''}`,
    view: SIDES.find((side) => side === view) ?? null,
    box: placed ? (box as number[]) : null,
    sha256: text(sha256),
    pixels: cut ? (pixels as number[]) : null,
  };
}
const known = (value: unknown): Result | null =>
  value === 'pass' || value === 'incomplete' || value === 'fail' ? value : null;

export function readReport(value: unknown): Report {
  const report = record(value);
  const checksOf = (of: unknown) => rows(of).map(readCheck);
  const all = checksOf(report.checks);
  // A part gives its checks, or only how many there are. Then they stand in the list of the whole report.
  const counted = new Set(rows(report.parts).map(record).flatMap((p) => (count(p.checks) !== null && text(p.name) ? [text(p.name)] : [])));
  const shortened: Record<string, number> = Object.fromEntries(
    Object.entries(record(report.shortened)).flatMap(([name, n]) => ((count(n) ?? 0) > 0 ? [[name, n as number]] : [])),
  );
  return {
    result: known(report.result),
    parts: rows(report.parts).map((each, i) => {
      const part = record(each);
      const name = text(part.name) ?? `Part ${i + 1}, without a name`;
      const step = text(record(part.files).step);
      const own = count(part.checks) === null ? checksOf(part.checks) : all.filter((c) => c.part !== null && c.part === part.name);
      return {
        // A report that does not say it still shows it by the part's file.
        ...{ name, title: text(part.title) ?? name, built: typeof part.built === 'boolean' ? part.built : step ? true : null },
        ...{ result: known(part.result), message: text(part.message), step, depth: text(part.depth_source) },
        checks: own,
        more: shortened.checks ? Math.max((count(part.checks) ?? 0) - own.length, 0) : 0,
      };
    }),
    checks: all.filter((c) => !counted.has(c.part)),
    lists: readLists(report),
    shortened,
    concerns: rows(report.concerns).map(readConcern),
    views: list(report.views).flatMap((each) => {
      const { view, outline, average_mm, largest_mm, overlap, places, not_measured } = record(each);
      const name = text(view);
      const [average, largest, share, all, not] = [average_mm, largest_mm, overlap, places, not_measured].map(count);
      return name === null ? [] : { view: name, outline: text(outline), average, largest, overlap: share, places: all, notMeasured: not };
    }),
    rules: rulesOf(report),
    files: Object.fromEntries(Object.entries(record(report.files)).filter(([, name]) => text(name))) as Record<string, string>,
  };
}

function rulesOf({ rules_used, rules_not_followed, rules_unreadable, rules_not_listed }: Loose): RulesUsed {
  const read = (from: unknown) =>
    Array.isArray(from)
      ? from.map(record).flatMap(({ rule_id, version, reason }) => (text(rule_id) ? [{ rule: text(rule_id)!, version: count(version), reason: text(reason) }] : []))
      : null;
  const [used, notFollowed] = [read(rules_used), read(rules_not_followed)];
  return {
    used,
    notFollowed,
    damaged: list(rules_unreadable).length,
    notShown: list(rules_used).length - (used?.length ?? 0) + list(rules_not_followed).length - (notFollowed?.length ?? 0) + (count(rules_not_listed) ?? 0),
  };
}

/** What a running build does now. Its steps differ in length, so this is no share of the time. */
export function progressOf(job: JobData, otherwise = 'Building'): string {
  const { done, total, step } = record((job as { progress?: unknown }).progress);
  const [is, all] = [count(done), count(total)];
  const steps = is !== null && all !== null && all > 0 ? `${is} of ${all} steps done` : null;
  return [text(step) ?? otherwise, steps].filter(Boolean).join(', ');
}

/** The result of one part, which its own checks can only make worse. */
export function resultOf({ built, result, checks }: BuiltPart): Result | null {
  if (built === false || result === 'fail' || checks.some((c) => c.result === 'fail')) return 'fail';
  return result === 'pass' && (!built || checks.some((c) => c.result !== 'pass')) ? 'incomplete' : result;
}

/** The planned parts that the build did not make. */
export const absentFrom = (report: Report) => report.parts.filter((p) => p.built === false);

/** The names of things in one phrase, with not more than three of them. */
export function named(names: string[]): string {
  const some = names.length > 3 ? [...names.slice(0, 2), `${names.length - 2} more parts`] : names;
  return some.length > 1 ? `${some.slice(0, -1).join(', ')} and ${some.at(-1)}` : (some[0] ?? '');
}

/** A reason as a sentence of its own. The build writes it as the end of one. */
export const asSentence = (words: string | null) => (words ? `${words[0].toUpperCase()}${words.slice(1).replace(/\.?$/, '.')}` : 'The build gives no reason.');
/** role is null if only the build says that the part is not there. The check of the rules then did not know it. */
export type LostPart = { name: string; title: string; role: string | null; reason: string | null };
/** Every part that the build or the check of its rules calls missing. */
export function lostParts(report: Report, missing: MissingPart[]): LostPart[] {
  const absent = absentFrom(report).map(({ name, title, message }): LostPart => ({ name, title, role: null, reason: message }));
  const told = missing.map(({ name, role, reason }): LostPart => {
    const words = role.replace(/[-_.]/g, ' ');
    return { name, title: absent.find((p) => p.name === name)?.title ?? words[0].toUpperCase() + words.slice(1), role, reason };
  });
  return [...told, ...absent.filter((p) => !missing.some((m) => m.name === p.name))];
}
/**
 * The missing parts that keep a rule from being checked for the whole vehicle. rule is null if this version of it is
 * not known here. In doubt a part counts, because a rule must never look met only because a part is not there.
 * A rule for some parts only relies on the check to say when it needs others too. A new kind of check that does not
 * say so would go unnoticed here.
 */
export function heldBackBy(lost: LostPart[], { status, version }: Pick<RuleSummary, 'status' | 'version'>, rule: Rule | null): LostPart[] {
  if (!rule || (rule.version ?? 1) !== version) return status === 'met' ? lost : [];
  if (!rule.check) return []; // Nobody can check it by measuring, whatever was built.
  const roles = rule.parts?.length ? rule.parts : rule.check.kind === 'joint_width' ? rule.check.between.flat() : [];
  if (!roles.length) return lost;
  return lost.filter(({ name, role }) => (role ? roles.includes(role) : status === 'met' || roles.some((r) => name.includes(r))));
}

/** One sentence on a finished build. It says passed only when the job and everything in its report do. */
export function verdict(job: JobData, report: Report): { result: Result | null; words: string } {
  const { result, words } = outcome(job, report);
  const length = report.concerns.length + (report.shortened.concerns ?? 0);
  return { result, words: length ? `${words} ${length} quality ${length === 1 ? 'concern' : 'concerns'}.` : words };
}
function outcome(job: JobData, report: Report): { result: Result | null; words: string } {
  const said = known((job as { checks?: unknown }).checks);
  // The checks of a part that is not there only say again that it is not there.
  const failed = [...report.checks, ...report.parts.flatMap((p) => (p.built === false ? [] : p.checks))].filter((c) => c.result === 'fail').length;
  const missing = absentFrom(report).map((p) => p.title);
  const bad = report.parts.filter((p) => p.built !== false && p.result === 'fail' && !p.checks.some((c) => c.result === 'fail')).length;
  const faults = [
    failed && `${failed} ${failed === 1 ? 'check' : 'checks'} failed`,
    bad && `${bad} ${bad === 1 ? 'part' : 'parts'} failed`,
  ].filter(Boolean);
  // The numbers in the report count more than its summary.
  if (missing.length || faults.length || said === 'fail' || report.result === 'fail') {
    // A build that lost a part has less to fail in, so that comes before every number.
    const lost = `Not complete: ${named(missing)} ${missing.length === 1 ? 'is' : 'are'} missing.`;
    if (missing.length) return { result: 'fail', words: faults.length ? `${lost} In the rest, ${faults.join(', ')}.` : lost };
    return { result: 'fail', words: `Built, ${faults.join(', ') || 'but a check failed'}.` };
  }
  if (said === null) return { result: null, words: 'Built. The service does not say whether its checks passed.' };
  const passed =
    said === 'pass' &&
    report.result === 'pass' &&
    report.parts.length > 0 &&
    report.parts.every((p) => resultOf(p) === 'pass') &&
    report.checks.every((c) => c.result === 'pass') &&
    !report.lists.left_out.length &&
    !report.lists.missing.length;
  return passed
    ? { result: 'pass', words: 'Built, and its checks passed.' }
    : { result: 'incomplete', words: 'Built, but not everything was made or checked.' };
}

/** The files of a build, with the CAD file of the whole vehicle first. */
export function filesOf(job: JobData, { files, parts }: Report): { name: string; label: string }[] {
  const labels = new Map<string, string>([
    [files.assembly ?? 'assembly.step', 'CAD file, all parts (STEP)'],
    [files.glb ?? 'vehicle.glb', '3D model (GLB)'],
    ...parts.flatMap((p): [string, string][] => (p.step ? [[p.step, `${p.title} (STEP)`]] : [])),
    [files.report ?? 'report.json', 'Full report'],
  ]);
  const order = [...labels.keys()];
  const rank = (name: string) => (labels.has(name) ? order.indexOf(name) : order.length);
  return job.artifacts
    .map(({ name }) => ({ name, label: labels.get(name) ?? name }))
    .sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name));
}

/** What the window shows of the quick check. It never promises that a build will pass. */
export type QuickCheck = {
  revision: number;
  buildable: boolean | null;
  folder: string | null;
  lists: Lists;
  /** What only the build itself can tell. */
  later: string;
};
/** The code of the entry in which the service says that itself. Older ones do not. */
const LATER = 'checked_in_build';
export function readQuick(value: unknown, revision: number): QuickCheck {
  const { buildable, unsuitable_folder, assumptions } = record(value);
  const said = rows(assumptions).find((each) => record(each).code === LATER);
  return {
    revision,
    buildable: typeof buildable === 'boolean' ? buildable : null,
    folder: text(unsuitable_folder),
    lists: readLists({ ...record(value), assumptions: rows(assumptions).filter((each) => record(each).code !== LATER) }),
    later: said ? asSentence(readItem(said).sentence) : 'The body itself is checked during the build.',
  };
}

/** One placed part for each built one, so the tree and the view treat them like any other. */
export function asAssembly(parts: BuiltPart[], shapes: Shapes): AssemblyData {
  const shown = parts.filter((p) => shapes.has(p.name));
  return {
    ...EMPTY,
    parts: shown.map((p) => ({
      ...{ part_id: p.name, revision: 1, slug: p.title, family: 'built', bounds: null, mass_kg: null },
      ...{ material_slots: [], sockets: [], parameters: {}, unknown_reasons: {} },
    })) as unknown as AssemblyData['parts'],
    instances: shown.map((p) => ({
      ...{ instance_id: p.name, part_id: p.name, part_revision: 1, slug: p.title, parent_id: null, visible: true },
      transform: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] },
    })) as unknown as AssemblyData['instances'],
  };
}

export type OpenBuild = { jobId: string; revision: number; words: string; result: Result | null; shapes: Shapes; assembly: AssemblyData; absent: string[] };
export type BuildState = ReturnType<typeof useBuild>;

/** Lives in the studio, because an unanswered start and the shown result must outlast the panel. */
export function useBuild(state: ProjectState, onShow: () => void) {
  const { setNotice, latest } = state;
  const [type, setType] = useState<JobType | null | undefined>(undefined);
  const [typeError, setTypeError] = useState('');
  const [quick, setQuick] = useState<QuickCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [quickError, setQuickError] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pending, setPending] = useState<string | null>(null);
  const [opened, setOpened] = useState<OpenBuild | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  /** The file being saved, as its job and name. */
  const [saving, setSaving] = useState<string | null>(null);
  const asked = useRef({ show: 0, check: 0 }); // Only the latest request of each kind counts.

  const load = useCallback(async () => {
    setTypeError('');
    try {
      setType((await api.capabilities()).job_types.find((t) => t.name === BUILD) ?? null);
    } catch (e) {
      setTypeError((e as ApiError).message);
    }
  }, []);
  const check = useCallback(async (projectId: string, revision: number) => {
    const request = ++asked.current.check;
    setChecking(true);
    setQuickError('');
    try {
      const answer = readQuick(await api.vehicleCheck(projectId, revision), revision);
      if (request === asked.current.check) setQuick(answer);
    } catch (e) {
      if (request === asked.current.check) setQuickError((e as ApiError).message);
    }
    if (request === asked.current.check) setChecking(false);
  }, []);

  async function start() {
    if (busy || (!pending && !type?.available)) return;
    const { project_id, revision } = latest!.project;
    setBusy(true);
    setError('');
    const answer = await sendJob(state, pending ?? jobBody(project_id, revision, BUILD, '{}'));
    setBusy(false);
    setPending(answer.pending ?? null);
    if (!answer.job) return setError(answer.error);
    setNotice({ text: `Started a build of revision ${answer.job.base_revision}.` });
  }

  const close = useCallback(() => {
    asked.current.show++;
    setOpened(null);
    setLoading(null);
  }, []);
  /** The view could not draw the parts. Go back to the project, which it can always draw. */
  const fail = useCallback(() => {
    close();
    setNotice({ text: 'The build could not be shown. The view could not draw its shapes.', bad: true });
  }, [close, setNotice]);
  async function show(job: JobData) {
    const request = ++asked.current.show;
    setLoading(job.job_id);
    try {
      const report = readReport(job.report);
      const file = await api.artifact(job.job_id, report.files.glb ?? 'vehicle.glb');
      const shapes = await readBuild(file, report.parts.map((p) => p.name));
      if (request !== asked.current.show) return;
      onShow();
      const { words, result } = verdict(job, report);
      const absent = report.parts.filter((p) => p.built !== false && !shapes.has(p.name)).map((p) => p.title);
      const assembly = asAssembly(report.parts, shapes);
      setOpened({ jobId: job.job_id, revision: job.base_revision, words, result, shapes, assembly, absent });
      setNotice({ text: `The view shows the build of revision ${job.base_revision}.` });
    } catch (e) {
      if (request !== asked.current.show) return;
      setNotice({ text: `The build could not be shown. ${(e as Error).message}`, bad: true });
    }
    setLoading(null);
  }
  async function saveFile(job: JobData, name: string) {
    setSaving(`${job.job_id}/${name}`);
    try {
      const path = await api.saveArtifact(job.job_id, name);
      setNotice({ text: path ? `Saved ${path}` : `Downloaded ${name}.` });
    } catch (e) {
      setNotice({ text: `${name} was not saved. ${(e as Error).message}`, bad: true });
    }
    setSaving(null);
  }

  // A check of another revision says nothing about this one.
  const current = quick?.revision === latest?.project.revision ? quick : null;
  return {
    ...{ type, typeError, load, quick: current, checking, quickError, check, start, busy, error, pending },
    ...{ opened, loading, show, close, fail, saveFile, saving },
  };
}

/** Asks again when the panel opens and after each new revision. */
export function useQuickCheck(build: BuildState, projectId: string, revision: number) {
  const { load, check, type } = build;
  useEffect(() => void load(), [load]);
  useEffect(() => {
    if (type?.available) void check(projectId, revision);
  }, [type?.available, projectId, revision, check]);
}
