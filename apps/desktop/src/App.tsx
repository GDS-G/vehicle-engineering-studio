import { useEffect, useRef, useState } from 'react';
import { ProjectBrowser } from './ProjectBrowser';
import { BackupNews, Restore } from './Settings';
import { Studio } from './Studio';

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const isProjectId = (text: string) => UUID.test(text);

function current(): string | null {
  const id = location.hash.replace(/^#\/project\//, '');
  return isProjectId(id) ? id : null;
}

export type Hold = ((leave: () => void) => void) | null;

export function App() {
  const [projectId, setProjectId] = useState(current);
  const shown = useRef(projectId);
  /** Set by a project with unsaved work. It asks the person, and calls back if they leave. */
  const hold = useRef<Hold>(null);
  useEffect(() => {
    const follow = () => {
      const next = current();
      if (next === shown.current) return;
      if (hold.current) {
        // The address has changed already, so put it back while the person decides.
        history.pushState(null, '', `#/project/${shown.current}`);
        return hold.current(() => leave(next));
      }
      shown.current = next;
      setProjectId(next);
    };
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  }, []);
  const open = (id: string | null) => {
    location.hash = id ? `/project/${id}` : '/';
  };
  const leave = (to: string | null) => {
    hold.current = null;
    open(to);
  };
  return (
    <>
      {projectId ? (
        <Studio key={projectId} projectId={projectId} hold={hold} onClose={() => leave(null)} />
      ) : (
        <ProjectBrowser onOpen={open} />
      )}
      <BackupNews />
      <Restore />
    </>
  );
}
