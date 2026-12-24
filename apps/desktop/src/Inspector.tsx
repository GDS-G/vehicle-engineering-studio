import type { FormEvent, KeyboardEvent, ReactNode } from 'react';
import type { AssemblyData, Instance, Project } from './api';
import { SpecForm, type SpecEditor, type TracedSizes } from './SpecForm';
import { choiceName, CHOICES, choices, degrees, localMatrix, number, isOptional, parseMm, partOf, reasonIn, sizeIn, SIZES, sizes, specForm, specWarnings, vector, worldMatrices, yawPitchRoll, type Vec3 } from './model';
import { draftValue, type ProjectState } from './useProject';

const Row = ({ name, children }: { name: string; children: ReactNode }) => (
  <>
    <dt>{name}</dt>
    <dd>{children}</dd>
  </>
);
const Unknown = ({ reason }: { reason?: string }) => (
  <span className="unknown">
    <b>Unknown.</b> {reason ?? 'No reason recorded'}
  </span>
);
const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="group" aria-label={title}>
    <h3>{title}</h3>
    {children}
  </section>
);
const range = (min: Vec3, max: Vec3) =>
  max.map((v, i) => number(v - min[i])).join(' × ');

function MoveForm({ state, item }: { state: ProjectState; item: Instance }) {
  const { draft, latest, busy, edit, apply, discard } = state;
  const mine = draft?.instanceId === item.instance_id ? draft : null;
  const saved = item.transform.translation_mm;
  const stale = mine !== null && !mine.pending && mine.baseRevision !== latest!.project.revision;
  const locked = busy || state.past !== null || (draft !== null && !mine) || Boolean(mine?.pending) || stale;
  const value = mine && draftValue(mine);
  const valid = !mine || value !== null;
  const ready = valid && value?.some((v, i) => v !== saved[i]);

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>, axis: number) {
    if (event.key === 'Escape' && mine && !mine.pending) return discard();
    const step = event.key === 'ArrowUp' ? 1 : event.key === 'ArrowDown' ? -1 : 0;
    const value = parseMm(event.currentTarget.value);
    if (!step || value === null || locked) return;
    event.preventDefault();
    edit(item, axis, String(Number((value + step * (event.shiftKey ? 10 : 1)).toFixed(6))));
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (mine && !locked && ready) void apply();
  };
  return (
    <form className="move" onSubmit={submit} aria-label={`Position of ${item.slug}`}>
      <div className="axes">
        {['X', 'Y', 'Z'].map((axis, i) => {
          const text = mine?.text[i] ?? String(saved[i]);
          return (
            <label key={axis} className={mine && parseMm(text) !== saved[i] ? 'changed' : undefined}>
              <span>{axis}</span>
              <input
                inputMode="decimal"
                autoComplete="off"
                aria-label={`${axis} position in millimetres`}
                aria-invalid={parseMm(text) === null}
                value={text}
                readOnly={locked}
                onChange={(e) => edit(item, i, e.target.value)}
                onKeyDown={(e) => onKeyDown(e, i)}
              />
            </label>
          );
        })}
      </div>
      {!valid && <p className="form-error">Enter plain numbers up to ±1,000,000 mm.</p>}
      {mine && !stale && !mine.pending && (
        <>
          <p className="hint">Preview only. Findings update after you apply the move.</p>
          <div className="actions">
            <button className="primary" disabled={busy || !ready}>
              Apply move
            </button>
            <button type="button" onClick={discard} disabled={busy}>
              Discard
            </button>
          </div>
        </>
      )}
    </form>
  );
}

/** Shown above everything else while a move is unsaved for any reason other than ordinary typing. */
function DraftStatus({ state, onSelect }: { state: ProjectState; onSelect: (id: string) => void }) {
  const { draft, latest, busy, apply, discard } = state;
  if (!draft || !latest) return null;
  const current = latest.project.assembly?.instances.find((i) => i.instance_id === draft.instanceId);
  const value = draftValue(draft);
  if (draft.pending) {
    return (
      <div className="alert" role="alert">
        <h3>Move not confirmed</h3>
        <p>
          {draft.error} The move of {draft.slug} may or may not be saved. Checking again cannot apply it
          twice.
        </p>
        <div className="actions">
          <button className="primary" onClick={() => void apply()} disabled={busy}>
            Check again
          </button>
          <button onClick={discard} disabled={busy}>
            Reload project
          </button>
        </div>
      </div>
    );
  }
  if (draft.baseRevision !== latest.project.revision) {
    const now = current?.transform.translation_mm;
    return (
      <div className="alert" role="alert">
        <h3>The project changed while you were editing</h3>
        <p>
          Your move of {draft.slug} started from revision {draft.baseRevision}. The project is now at revision{' '}
          {latest.project.revision}. Your move is not saved.
        </p>
        {now ? (
          <table className="compare">
            <thead>
              <tr>
                <th>Position, mm</th>
                <th>X</th>
                <th>Y</th>
                <th>Z</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  [`Revision ${draft.baseRevision}`, draft.from.map((v) => number(v))],
                  [`Revision ${latest.project.revision}`, now.map((v) => number(v))],
                  ['Your move', value ? value.map((v) => number(v)) : draft.text],
                ] as [string, string[]][]
              ).map(([name, cells]) => (
                <tr key={name}>
                  <th>{name}</th>
                  {cells.map((c, i) => (
                    <td key={i}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>{draft.slug} no longer exists, so this move cannot be applied.</p>
        )}
        {current && current.parent_id !== draft.parentId && (
          <p>
            <b>{draft.slug} now has a different parent.</b> The same numbers would place it somewhere else.
          </p>
        )}
        <div className="actions">
          {current && value && (
            <button className="primary" onClick={() => void apply()} disabled={busy}>
              Apply to revision {latest.project.revision}
            </button>
          )}
          <button onClick={discard} disabled={busy}>
            Discard my move
          </button>
        </div>
      </div>
    );
  }
  if (draft.error) {
    return (
      <div className="alert" role="alert">
        <h3>The move was rejected</h3>
        <p>{draft.error}</p>
      </div>
    );
  }
  return (
    <p className="draft-note">
      Unsaved move of{' '}
      <button className="link" onClick={() => onSelect(draft.instanceId)}>
        {draft.slug}
      </button>
    </p>
  );
}

type SpecProps = { spec: SpecEditor; traced: TracedSizes };

function ProjectDetails({ project, assembly, past, spec: editor, traced }: SpecProps & {
  project: Project;
  assembly: AssemblyData;
  past: boolean;
}) {
  const spec = past ? project.vehicle_spec : editor.saved;
  return (
    <>
      <div className="title">
        <h2>{project.name}</h2>
        <span className="muted">Project</span>
      </div>
      <Section title="Contents">
        <dl>
          <Row name="Parts">{assembly.parts.length}</Row>
          <Row name="Instances">{assembly.instances.length}</Row>
          <Row name="Joints">{assembly.joints.length}</Row>
          <Row name="Mated pairs">{assembly.mates.length}</Row>
          <Row name="Materials">{assembly.materials.length}</Row>
          <Row name="Schema">{project.schema_version}</Row>
          <Row name="Project ID">
            <span className="code">{project.project_id}</span>
          </Row>
        </dl>
      </Section>
      <Section title="Vehicle specification">
        {editor.form && !past ? (
          <SpecForm spec={editor} traced={traced} />
        ) : (
          <>
            {spec ? (
              <dl>
                <Row name="Name">{spec.name}</Row>
                {choices.map((choice) => (
                  <Row key={choice} name={CHOICES[choice].label}>
                    {spec[choice] ? choiceName(choice, spec[choice]) : <span className="unknown">Not chosen</span>}
                  </Row>
                ))}
                {sizes.map((size) => (
                  <Row key={size} name={SIZES[size]}>
                    {sizeIn(spec, size) === null && isOptional(size) ? (
                      <span className="unknown">Not given</span>
                    ) : sizeIn(spec, size) === null ? (
                      <Unknown reason={reasonIn(spec, size)} />
                    ) : (
                      `${number(sizeIn(spec, size)!)} ${size === 'rim_diameter_in' ? 'in' : 'mm'}`
                    )}
                  </Row>
                ))}
                <Row name="Provenance">{spec.provenance}</Row>
              </dl>
            ) : (
              <p className="hint">No vehicle specification has been set.</p>
            )}
            {spec &&
              Object.entries(specWarnings(specForm(spec))).map(([size, words]) => (
                <p key={size} className="warn">
                  {words}
                </p>
              ))}
            {!past && <button onClick={editor.start}>{spec ? 'Edit sizes' : 'Set sizes'}</button>}
          </>
        )}
      </Section>
      <p className="hint">Select a part in the tree or the view to inspect it.</p>
    </>
  );
}

type Props = SpecProps & {
  state: ProjectState;
  selectedId: string | null;
  onSelect: (id: string) => void;
};

export function Inspector({ state, selectedId, onSelect, spec, traced }: Props) {
  const { project } = state.shown!;
  const assembly = project.assembly ?? { materials: [], parts: [], instances: [], joints: [], mates: [] };
  const item = assembly.instances.find((i) => i.instance_id === selectedId);
  return (
    <aside className="panel inspector" aria-label="Inspector">
      <DraftStatus state={state} onSelect={onSelect} />
      <div className="scroll">
        {item ? (
          <InstanceDetails state={state} assembly={assembly} item={item} onSelect={onSelect} />
        ) : (
          <ProjectDetails project={project} assembly={assembly} past={state.past !== null} spec={spec} traced={traced} />
        )}
      </div>
    </aside>
  );
}

function InstanceDetails({
  state,
  assembly,
  item,
  onSelect,
}: {
  state: ProjectState;
  assembly: AssemblyData;
  item: Instance;
  onSelect: (id: string) => void;
}) {
  const part = partOf(assembly, item);
  const parent = assembly.instances.find((i) => i.instance_id === item.parent_id);
  const joint = assembly.joints.find((j) => j.child_instance_id === item.instance_id);
  const preview = !state.past && state.draft ? draftValue(state.draft) : null;
  const moved = preview ? { id: state.draft!.instanceId, translation: preview } : undefined;
  const world = worldMatrices(assembly.instances, moved).get(item.instance_id)!;
  const name = (id: string) => assembly.instances.find((i) => i.instance_id === id)?.slug ?? id;
  const mateOf = (socketId: string) => {
    for (const { a, b } of assembly.mates) {
      if (a.instance_id === item.instance_id && a.socket_id === socketId) return b.instance_id;
      if (b.instance_id === item.instance_id && b.socket_id === socketId) return a.instance_id;
    }
    return null;
  };
  const at = (m: typeof world) => [m.elements[12], m.elements[13], m.elements[14]];
  const travel = (value: number | null) =>
    value === null ? '' : joint?.kind === 'revolute' ? degrees(value) : `${number(value)} mm`;
  return (
    <>
      <div className="title">
        <h2>{item.slug}</h2>
        <span className="muted">
          {part.slug}, part revision {part.revision}
        </span>
      </div>
      <Section title={parent ? `Position in ${parent.slug}, mm` : 'Position in vehicle, mm'}>
        <MoveForm state={state} item={item} />
        <dl>
          <Row name={moved ? 'Preview' : 'In vehicle'}>{vector(at(world))} mm</Row>
          <Row name="Yaw, pitch, roll">
            {yawPitchRoll(item.transform.rotation_xyzw).map((v) => `${number(v)}°`).join(', ')}
          </Row>
          <Row name="Parent">
            {parent ? (
              <button className="link" onClick={() => onSelect(parent.instance_id)}>
                {parent.slug}
              </button>
            ) : (
              'Vehicle'
            )}
          </Row>
          <Row name="Collision">{item.collision_role}</Row>
        </dl>
      </Section>
      <Section title="Part">
        <dl>
          <Row name="Size">
            {part.bounds ? (
              `${range(part.bounds.minimum_mm, part.bounds.maximum_mm)} mm`
            ) : (
              <Unknown reason={part.unknown_reasons.bounds} />
            )}
          </Row>
          <Row name="Mass">
            {part.mass_kg !== null ? (
              `${number(part.mass_kg)} kg`
            ) : (
              <Unknown reason={part.unknown_reasons.mass_kg} />
            )}
          </Row>
          {Object.entries(part.parameters).map(([key, value]) => (
            <Row key={key} name={key}>
              {value === null ? <Unknown reason={part.unknown_reasons[`parameters.${key}`]} /> : String(value)}
            </Row>
          ))}
          <Row name="Family">{part.family}</Row>
          <Row name="Geometry">
            {part.artifacts.length
              ? `${part.artifacts.map((a) => a.role).join(', ')} on file`
              : 'None yet'}
          </Row>
          <Row name="Made by">
            {part.generator} {part.generator_version}
          </Row>
          <Row name="Provenance">{part.provenance}</Row>
        </dl>
      </Section>
      <Section title={`Sockets (${part.sockets.length})`}>
        {part.sockets.map((socket) => {
          const other = mateOf(socket.socket_id);
          return (
            <div className="entry" key={socket.socket_id}>
              <h4>{socket.name}</h4>
              <dl>
                <Row name="Mated to">
                  {other ? (
                    <button className="link" onClick={() => onSelect(other)}>
                      {name(other)}
                    </button>
                  ) : (
                    <span className="warn">Not mated</span>
                  )}
                </Row>
                <Row name="Role">
                  {socket.role}, accepts {socket.mates_with.join(', ')}
                </Row>
                <Row name="Interface">{socket.interface_type}</Row>
                <Row name="In part">{vector(at(localMatrix(socket.transform)))} mm</Row>
                <Row name="Tolerance">
                  {number(socket.position_tolerance_mm)} mm, {degrees(socket.angle_tolerance_rad)}
                </Row>
              </dl>
            </div>
          );
        })}
        {!part.sockets.length && <p className="hint">This part has no sockets.</p>}
      </Section>
      <Section title="Joint">
        {joint ? (
          <dl>
            <Row name="Name">{joint.slug}</Row>
            <Row name="Kind">{joint.kind}</Row>
            {joint.axis && (
              <>
                <Row name="Axis">{vector(joint.axis, 3)}</Row>
                <Row name="Travel">
                  {travel(joint.minimum)} to {travel(joint.maximum)}
                </Row>
                <Row name="Rest">{travel(joint.rest)}</Row>
              </>
            )}
            {joint.drive_channel && <Row name="Driven by">{joint.drive_channel}</Row>}
          </dl>
        ) : (
          <p className="hint">No joint. This instance is fixed to its parent.</p>
        )}
      </Section>
      <Section title="Materials">
        {part.material_slots.map((slot) => {
          const material = assembly.materials.find((m) => m.material_id === slot.material_id);
          return (
            <div className="entry" key={slot.name}>
              <h4>{slot.name}</h4>
              {material ? (
                <dl>
                  <Row name="Material">
                    <span
                      className="swatch"
                      style={{
                        background: `color(srgb-linear ${material.base_color_rgba.slice(0, 3).join(' ')})`,
                      }}
                    />
                    {material.slug}
                  </Row>
                  <Row name="Metallic">{number(material.metallic)}</Row>
                  <Row name="Roughness">{number(material.roughness)}</Row>
                  <Row name="Transmission">{number(material.transmission)}</Row>
                </dl>
              ) : (
                <p className="hint">No material assigned.</p>
              )}
            </div>
          );
        })}
        {!part.material_slots.length && <p className="hint">This part has no material slots.</p>}
      </Section>
    </>
  );
}

