// The API has no project list yet, so remember which project IDs were opened here. Only IDs are kept.
const KEY = 'ves.recent-projects';

export function recentIds(): string[] {
  try {
    const ids = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return Array.isArray(ids) ? ids.filter((id) => typeof id === 'string') : [];
  } catch {
    return [];
  }
}
export function remember(id: string) {
  localStorage.setItem(KEY, JSON.stringify([id, ...recentIds().filter((x) => x !== id)].slice(0, 30)));
}
export function forget(id: string) {
  localStorage.setItem(KEY, JSON.stringify(recentIds().filter((x) => x !== id)));
}
