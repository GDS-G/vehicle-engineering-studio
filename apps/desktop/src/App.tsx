import { useEffect, useState } from 'react';
import { ProjectBrowser } from './ProjectBrowser';
import { Studio } from './Studio';

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
export const isProjectId = (text: string) => UUID.test(text);

function current(): string | null {
  const id = location.hash.replace(/^#\/project\//, '');
  return isProjectId(id) ? id : null;
}

export function App() {
  const [projectId, setProjectId] = useState(current);
  useEffect(() => {
    const follow = () => setProjectId(current());
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  }, []);
  const open = (id: string | null) => {
    location.hash = id ? `/project/${id}` : '/';
  };
  return projectId ? (
    <Studio key={projectId} projectId={projectId} onClose={() => open(null)} />
  ) : (
    <ProjectBrowser onOpen={open} />
  );
}
