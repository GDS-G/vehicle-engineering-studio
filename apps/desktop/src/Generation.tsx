import { api } from './api';
import { Mark } from './Jobs';
import { usePolled } from './usePolled';
import type { ProjectState } from './useProject';

export function Generation({ state }: { state: ProjectState }) {
  const { project } = state.shown!;
  const nodes = project.graph?.nodes ?? [];
  const { data, error } = usePolled(
    () => api.graph(project.project_id, project.revision),
    `${project.project_id}@${project.revision}`,
  );
  if (!nodes.length) {
    return (
      <p className="empty">
        No generation steps. They describe how parts are built and are added through the command line or
        API.
      </p>
    );
  }
  const byId = new Map(nodes.map((n) => [n.node_id, n]));
  const status = (id: string) => {
    if (!data) return <span className="muted">Loading</span>;
    if (data.missing_outputs.includes(id)) return <Mark kind="error">Output file missing</Mark>;
    if (data.dirty.includes(id)) return <Mark kind="warning">Needs building</Mark>;
    return 'Up to date';
  };
  return (
    <>
      {error && <p className="form-error">Build status could not be loaded. {error}</p>}
      <table className="grid">
        <thead>
          <tr>
            <th>Step</th>
            <th>Status</th>
            <th>Kind</th>
            <th>Generator</th>
            <th>Inputs</th>
          </tr>
        </thead>
        <tbody>
          {(data?.order ?? nodes.map((n) => n.node_id)).map((id) => {
            const node = byId.get(id)!;
            return (
              <tr key={id}>
                <td>{id}</td>
                <td className="severity">{status(id)}</td>
                <td>{node.kind}</td>
                <td>
                  {node.generator}, version {node.generator_version}
                </td>
                <td>{node.inputs.join(', ') || <span className="muted">None</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}
