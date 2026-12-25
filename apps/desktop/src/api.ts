// Transport to the VES API. In a browser the dev proxy adds the token. In the desktop shell the
// Rust side makes the request, so the token never reaches the page in either case.
import { specVersion } from './model';
import { invoke, isTauri } from '@tauri-apps/api/core';
import type {
  ActivateRule,
  ConfirmRule,
  AddedConcern,
  AcceptDeviation,
  ActivityList,
  Assembly,
  BuildRules,
  BuildRulesReport,
  ChangeRule,
  Command,
  CommandResult,
  Deviation,
  Deviations,
  DrawingDeleted,
  DrawingList,
  Finding,
  GenerationGraph,
  GraphStatus,
  InstanceRef,
  Job,
  JobRequest,
  KeptFilesDeleted,
  KeptFilesList,
  Joint,
  JointRef,
  Mate,
  MateRef,
  Material,
  Outline,
  OutlineDrawing,
  OutlineRef,
  PartDefinition,
  PartInstance,
  PlaceDrawing,
  PlacedDrawing,
  ProjectSummary,
  ProposeRule,
  RevisionSummary,
  Rule,
  RuleFindings,
  SetSettings,
  SettleDeviation,
  Settings,
  Snapshot,
  Storage,
  VehicleConcerns,
  VehicleSpec,
} from './contracts.gen';

/** Responses always carry defaulted fields, which the schema marks optional for requests. */
export type Full<T> = T extends object ? { [K in keyof T]-?: Full<T[K]> } : T;
export type AssemblyData = Full<Assembly>;
/** Schema 1.6. The API leaves these out when they are not known. */
type Unsized = 'size_px' | 'tilt_degrees' | 'tilt_error_degrees';
type DrawingPlace = Full<Omit<OutlineDrawing, Unsized>> & Pick<OutlineDrawing, Unsized>;
export type OutlineData = Full<Omit<Outline, 'panel' | 'drawing'>> & Pick<Outline, 'panel'> & { drawing: DrawingPlace | null };
/** The API leaves assembly, graph and outlines out until the first edit to them. */
export type Project = Full<Omit<Snapshot, 'assembly' | 'graph' | 'outlines'>> & {
  outlines?: OutlineData[];
  assembly?: AssemblyData;
  graph?: Full<GenerationGraph>;
};
export type Instance = Full<PartInstance>;
export type Part = Full<PartDefinition>;
export type FindingData = Full<Finding>;
export type JobData = Full<Job>;

/** missing says what a job type lacks on this computer. timeout_s is the limit it gets when a request names none. */
export type JobType = { name: string; available: boolean; missing?: string | null; timeout_s?: number };

export type Edit =
  | { operation: 'set_vehicle_spec'; args: VehicleSpec }
  | { operation: 'define_material'; args: Material }
  | { operation: 'define_part'; args: PartDefinition }
  | { operation: 'attach_component'; args: PartInstance }
  | { operation: 'detach_component'; args: InstanceRef }
  | { operation: 'define_joint'; args: Joint }
  | { operation: 'connect_sockets'; args: Mate }
  | { operation: 'disconnect_sockets'; args: MateRef }
  | { operation: 'remove_joint'; args: JointRef }
  | { operation: 'define_outline'; args: Outline }
  | { operation: 'remove_outline'; args: OutlineRef };

/** status 0 means no answer arrived, so the outcome of a write is unknown. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

type Method = 'GET' | 'POST' | 'PUT' | 'DELETE';

async function send(method: Method, path: string, body?: unknown) {
  // A string is JSON text already.
  const payload = body === undefined || typeof body === 'string' ? body : JSON.stringify(body);
  if (isTauri()) {
    return invoke<{ status: number; body: string }>('api_request', { method, path, body: payload });
  }
  const response = await fetch(path, {
    method,
    body: payload,
    headers: payload ? { 'content-type': 'application/json' } : undefined,
    signal: AbortSignal.timeout(20_000),
  });
  return { status: response.status, body: await response.text() };
}

/** The desktop shell rejects with a sentence that says what went wrong. */
const noAnswer = (reason: unknown) =>
  new ApiError(0, 'no_response', typeof reason === 'string' ? reason : 'The VES API did not answer.');

function readable(body: string) {
  try {
    return JSON.parse(body);
  } catch {
    // A proxy that lost its upstream answers with plain text. A write may still have landed.
    throw new ApiError(0, 'no_response', 'The VES API did not return a readable answer.');
  }
}

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  let answer;
  try {
    answer = await send(method, path, body);
  } catch (reason) {
    throw noAnswer(reason);
  }
  const data = readable(answer.body);
  if (answer.status >= 200 && answer.status < 300) return data as T;
  throw refusal(answer.status, data);
}

// eslint-disable-next-line -- any JSON
function refusal(status: number, data: any) {
  if (data?.error?.code) return new ApiError(status, data.error.code, data.error.message);
  // The service tries a command against every kind it knows, and lists what each of them refused.
  const all = Array.isArray(data?.detail) ? data.detail : null;
  const own = all?.filter((d: { loc: unknown[] }) => /\bOutline\]$/.test(String(d.loc[2])) && d.loc.length === 3);
  const detail = all
    ? (own.length ? own : all).map((d: { msg: string }) => d.msg.replace(/^Value error, /, '')).join('; ')
    : (data?.detail ?? data?.error ?? `Request failed with status ${status}`);
  return new ApiError(status, 'rejected', String(detail));
}

/** A file as bytes. The service checks it before it sends it. command and args name it for the desktop shell. */
async function bytes(path: string, command: string, args: Record<string, string>, limit = 20_000): Promise<ArrayBuffer> {
  let refused: { status: number; body: string };
  try {
    // The shell rejects with the service's own answer, or with a sentence like api_request.
    if (isTauri()) return await invoke<ArrayBuffer>(command, args);
    const response = await fetch(path, { signal: AbortSignal.timeout(limit) });
    if (response.ok) return await response.arrayBuffer();
    refused = { status: response.status, body: await response.text() };
  } catch (reason) {
    if (typeof (reason as typeof refused)?.body !== 'string') throw noAnswer(reason);
    refused = reason as typeof refused;
  }
  throw refusal(refused.status, readable(refused.body));
}
/** One output file of a job. */
const download = (jobId: string, name: string) =>
  bytes(`/v1/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(name)}`, 'job_file', { jobId, name });

const DRAWING_MS = 300_000; // A drawing can have 64 MiB, and a disk can be slow.

/** Gives the file of a drawing to the project. The same file twice changes nothing. */
async function keepDrawing(projectId: string, sha256: string, name: string, file: Blob): Promise<void> {
  const named = encodeURIComponent(name);
  let answer: { status: number; body: string };
  try {
    if (isTauri()) {
      const headers = { 'x-project': projectId, 'x-digest': sha256, 'x-name': named };
      answer = await invoke('keep_drawing', new Uint8Array(await file.arrayBuffer()), { headers });
    } else {
      const path = `/v1/projects/${projectId}/drawings/${sha256}?name=${named}`;
      const headers = { 'content-type': 'application/octet-stream' };
      const response = await fetch(path, { method: 'PUT', body: file, headers, signal: AbortSignal.timeout(DRAWING_MS) });
      answer = { status: response.status, body: await response.text() };
    }
  } catch (reason) {
    throw noAnswer(reason);
  }
  const data = readable(answer.body);
  if (answer.status < 200 || answer.status >= 300) throw refusal(answer.status, data);
}

/** Saves a job's file for the person. Returns its full path in the desktop app, where the shell writes it. */
async function saveArtifact(jobId: string, name: string): Promise<string | null> {
  if (isTauri()) {
    try {
      return await invoke<string>('save_job_file', { jobId, name });
    } catch (reason) {
      const { status, body } = reason as { status: number; body: string };
      throw typeof body === 'string' ? refusal(status, readable(body)) : noAnswer(reason);
    }
  }
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([await download(jobId, name)]));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000); // The browser reads it after the click.
  return null;
}

/** What `ves backup` and `ves verify-backup` report. Only the first one tells the size. */
export type Backup = { backup: string; created_at: string; size_bytes: number; projects: number; drawings: number; damage: string[] };
/** Only the desktop app can ask for a place and write there. */
export const canBackUp = isTauri();
/** A command of the desktop shell that rejects with the service's own answer, or with a sentence. */
async function shell(command: string, args?: Record<string, unknown>): Promise<string | null> {
  try {
    return await invoke<string | null>(command, args);
  } catch (reason) {
    const { status, body } = reason as { status: number; body: string };
    throw typeof body === 'string' ? refusal(status, readable(body)) : noAnswer(reason);
  }
}
const reportOf = (text: string | null) => (text === null ? null : (readable(text) as Backup));
/** Saves all projects in one new file, at a place that the person chooses in a dialog. Null if they chose none. */
const backUp = async (name: string, allowDamaged: boolean) => reportOf(await shell('back_up', { name, allowDamaged }));
/** Lets the person choose a backup and reads all of it. Null if they chose none. Changes nothing. A new key names each choice. */
const chooseBackup = async (key: string) => reportOf(await shell('choose_backup', { key }));
/**
 * Puts the backup of this choice in the place of the present projects. Returns the folder that keeps those.
 * unreadable goes on although nobody can tell whether a job still runs in them. Without it, that is refused as `present_unreadable`.
 */
const restoreBackup = async (choice: { key: string; stamp: string; allowDamaged: boolean; unreadable: boolean }) =>
  (await shell('restore_backup', choice))!;
/** The folders with projects from before a restore, newest first. */
const keptProjects = () => (canBackUp ? invoke<string[]>('kept_projects') : Promise.resolve([]));

const PAGE = 500; // The most the API returns at once.

const at = (revision?: number) => (revision === undefined ? '' : `?revision=${revision}`);

export const api = {
  create: (name: string, creationKey: string) =>
    request<Project>('POST', '/v1/projects', { name, creation_key: creationKey }),
  /** Every project. The API pages them by ID. */
  projects: async () => {
    const all: ProjectSummary[] = [];
    for (;;) {
      const after = all.length ? `&after=${all[all.length - 1].project_id}` : '';
      const page = await request<ProjectSummary[]>('GET', `/v1/projects?limit=${PAGE}${after}`);
      all.push(...page);
      if (page.length < PAGE) return all;
    }
  },
  /** The newest revisions, newest first. */
  revisions: async (id: string, count: number) => {
    const all: RevisionSummary[] = [];
    while (all.length < count) {
      const limit = Math.min(PAGE, count - all.length);
      const before = all.length ? `&before=${all[all.length - 1].revision}` : '';
      const page = await request<RevisionSummary[]>('GET', `/v1/projects/${id}/revisions?limit=${limit}${before}`);
      all.push(...page);
      if (page.length < limit) break;
    }
    return all;
  },
  snapshot: (id: string, revision?: number) =>
    request<Project>('GET', `/v1/projects/${id}/snapshot${at(revision)}`),
  findings: (id: string, revision?: number) =>
    request<FindingData[]>('GET', `/v1/projects/${id}/findings${at(revision)}`),
  graph: (id: string, revision: number) =>
    request<GraphStatus>('GET', `/v1/projects/${id}/graph${at(revision)}`),
  jobs: (id: string) => request<JobData[]>('GET', `/v1/projects/${id}/jobs`),
  artifact: download,
  saveArtifact,
  /** What a vehicle build of a saved revision would lack. A read that starts nothing. */
  vehicleCheck: (id: string, revision: number) =>
    request<unknown>('GET', `/v1/projects/${id}/vehicle-check${at(revision)}&plan=false`),
  capabilities: () => request<{ job_types: JobType[] }>('GET', '/v1/capabilities'),
  /** body comes from jobBody. Resend it unchanged if the outcome is unknown. */
  startJob: (id: string, body: string) => request<JobData>('POST', `/v1/projects/${id}/jobs`, body),
  /** What ended jobs of all projects left on the disk, newest first. */
  keptFiles: () => request<KeptFilesList>('GET', '/v1/kept-files'),
  deleteKeptFiles: (jobId: string) => request<KeptFilesDeleted>('DELETE', `/v1/jobs/${jobId}/kept-files`),
  settings: () => request<Settings>('GET', '/v1/settings'),
  changeSettings: (change: SetSettings) => request<Settings>('PUT', '/v1/settings', change),
  storage: () => request<Storage>('GET', '/v1/storage'),
  backUp,
  chooseBackup,
  restoreBackup,
  keptProjects,
  activity: (limit: number) => request<ActivityList>('GET', `/v1/activity?limit=${limit}`),
  /** What the project keeps, and which drawing lies in which view. */
  drawings: (id: string) => request<DrawingList>('GET', `/v1/projects/${id}/drawings`),
  keepDrawing,
  drawingFile: (id: string, sha256: string) =>
    bytes(`/v1/projects/${id}/drawings/${sha256}`, 'drawing_file', { projectId: id, sha256 }, DRAWING_MS),
  /** sure also deletes a drawing that a view or an outline names. */
  deleteDrawing: (id: string, sha256: string, sure = false) =>
    request<DrawingDeleted>('DELETE', `/v1/projects/${id}/drawings/${sha256}${sure ? '?in_use=true' : ''}`),
  placeDrawing: (id: string, view: PlacedDrawing['view'], place: PlaceDrawing) =>
    request<PlacedDrawing>('PUT', `/v1/projects/${id}/drawing-views/${view}`, place),
  clearDrawingView: (id: string, view: PlacedDrawing['view'], version: number) =>
    request<DrawingList>('DELETE', `/v1/projects/${id}/drawing-views/${view}?expected_version=${version}`),
  shareDrawings: (id: string, aiMaySee: boolean) =>
    request<DrawingList>('PUT', `/v1/projects/${id}/drawing-access`, { ai_may_see: aiMaySee }),
  buildRules: () => request<BuildRules>('GET', '/v1/build-rules'),
  addRule: (rule: ProposeRule) => request<Rule>('POST', '/v1/build-rules', rule),
  changeRule: (id: string, rule: ChangeRule) => request<Rule>('PUT', `/v1/build-rules/${id}`, rule),
  /** All of it is what the person has read: the version, the rule that it switches off, and the vehicle that it is for. */
  confirmRule: (id: string, seen: ActivateRule) => request<Rule>('POST', `/v1/build-rules/${id}/confirm`, seen),
  withdrawRule: (id: string, seen: ConfirmRule) => request<Rule>('POST', `/v1/build-rules/${id}/withdraw`, seen),
  /** What a build-rules-check job found, rule by rule, and the places of one rule. */
  rulesReport: (jobId: string) => request<BuildRulesReport>('GET', `/v1/jobs/${jobId}/build-rules`),
  ruleFindings: (jobId: string, rule: string, limit: number) =>
    request<RuleFindings>('GET', `/v1/jobs/${jobId}/build-rules/${rule}?limit=${limit}`),
  deviations: (id: string) => request<Deviations>('GET', `/v1/projects/${id}/deviations`),
  acceptDeviation: (id: string, change: AcceptDeviation) => request<Deviation>('POST', `/v1/projects/${id}/deviations`, change),
  settleDeviation: (id: string, deviation: string, change: SettleDeviation) =>
    request<Deviation>('POST', `/v1/projects/${id}/deviations/${deviation}/settle`, change),
  /** The quality concerns of a build. Those that an AI client added stand in a list of their own. */
  concerns: (jobId: string) => request<Full<VehicleConcerns>>('GET', `/v1/jobs/${jobId}/concerns`),
  closeConcern: (jobId: string, concern: string, change: { expected_version: number; idempotency_key: string; reason: string | null }) =>
    request<Full<AddedConcern>>('POST', `/v1/jobs/${jobId}/added-concerns/${concern}/close`, change),
  cancelJob: (jobId: string) => request<JobData>('POST', `/v1/jobs/${jobId}/cancel`),
  submit: (command: Command) =>
    request<{ new_revision: CommandResult['new_revision'] }>('POST', `/v1/projects/${command.project_id}/commands`, command),
};

/** An outline that uses something new needs schema 1.6. Older versions of the program cannot open the project then. */
const outlineVersion = ({ use, view, closed, panel, drawing: d }: Outline) =>
  panel || (use === 'panel' && closed) || (use === 'silhouette' && (view === 'front' || view === 'rear')) || d?.size_px || d?.tilt_degrees != null
    ? '1.6'
    : '1.3';

/** Build one command. Keep the object and resend it unchanged if the outcome is unknown. */
export function toCommand(projectId: string, baseRevision: number, edit: Edit): Command {
  return {
    schema_version: edit.operation === 'set_vehicle_spec' ? specVersion(edit.args) : edit.operation === 'define_outline' ? outlineVersion(edit.args) : edit.operation === 'remove_outline' ? '1.3' : '1.1',
    project_id: projectId,
    base_revision: baseRevision,
    idempotency_key: crypto.randomUUID(),
    ...edit,
  };
}

/**
 * Build one job request as JSON text. params goes in as it was written, because a round trip through
 * JavaScript turns 10.0 into 10, and the service would take that for a different recipe.
 */
export function jobBody(projectId: string, baseRevision: number, type: string, params: string, timeoutS?: number) {
  const request = {
    schema_version: '1.2',
    project_id: projectId,
    base_revision: baseRevision,
    idempotency_key: crypto.randomUUID(),
    job_type: type,
    timeout_s: timeoutS,
  } satisfies JobRequest;
  return `${JSON.stringify(request).slice(0, -1)},"params":${params}}`;
}
