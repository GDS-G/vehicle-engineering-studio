// What a new user can do here, and an invented car to try it with.
import { useEffect, useRef, useState } from 'react';
import { api, toCommand, type ApiError, type Edit } from './api';
import type { Command, Outline, VehicleSpec } from './contracts.gen';
import { remember } from './recent';
import car from './sampleCar.json';

const NAME = 'Sample car';

function carEdits(): Edit[] {
  const spec = { ...car.spec, vehicle_id: crypto.randomUUID() } as VehicleSpec;
  const outlines = car.outlines.map((line) => ({ ...line, outline_id: crypto.randomUUID() }) as Outline);
  // The sizes come last. Without them nothing can be built, so an unfinished sample never looks finished.
  return [
    ...outlines.map((args): Edit => ({ operation: 'define_outline', args })),
    { operation: 'set_vehicle_spec', args: spec },
  ];
}

export function FirstSteps({ open, onOpen }: { open: boolean; onOpen: (id: string) => void }) {
  // Only at first: the list can change while the person reads, or while the sample is not complete.
  const [atFirst] = useState(open);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // What is still to send. A failed request keeps its key, so another try cannot do anything twice.
  const work = useRef<{ key: string; edits: Edit[]; project?: string; base: number; sent?: Command } | null>(null);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => void (live.current = false);
  }, []);

  async function openCar() {
    const todo = (work.current ??= { key: crypto.randomUUID(), edits: carEdits(), base: 0 });
    setBusy(true);
    setError('');
    try {
      todo.project ??= (await api.create(NAME, todo.key)).project_id;
      while (todo.edits.length) {
        todo.sent ??= toCommand(todo.project, todo.base, todo.edits[0]);
        todo.base = (await api.submit(todo.sent)).new_revision;
        todo.sent = undefined;
        todo.edits.shift();
      }
      work.current = null;
      remember(todo.project);
      if (live.current) onOpen(todo.project);
    } catch (e) {
      setError(`The sample car is not complete. ${(e as ApiError).message} Try again.`);
    }
    setBusy(false);
  }

  return (
    <details className="first" open={atFirst}>
      <summary>First steps</summary>
      <p>
        Here you turn the sizes and drawings of a vehicle into a preliminary 3D body. Nothing it makes is ready for
        production.
      </p>
      <ol>
        <li>
          <b>Enter the sizes.</b> Create a project and choose <i>Set sizes</i> on the right: length, width, height and
          wheelbase.
        </li>
        <li>
          <b>Trace your drawings.</b> Choose <i>Drawing</i> above the view, load a side view and mark its outline.
        </li>
        <li>
          <b>Build.</b> Open <i>Build</i> below the view. It first says what is missing, then builds the body and shows
          each part.
        </li>
      </ol>
      <p>You can also start with an invented car. It has steps 1 and 2 already, and it is a project like any other.</p>
      <button disabled={busy} onClick={() => void openCar()}>
        {busy ? 'Preparing the sample car' : 'Open a sample car'}
      </button>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </details>
  );
}
