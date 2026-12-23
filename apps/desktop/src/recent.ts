// Which projects were opened here, newest first, so the start page can put them on top. Only IDs are kept.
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
