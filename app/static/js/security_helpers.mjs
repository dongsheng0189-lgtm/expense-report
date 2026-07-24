export function parseLockKey(key) {
  const i = (key || '').indexOf('|');
  if (i < 0) return { uid: key || '', ip: '' };
  return { uid: key.slice(0, i), ip: key.slice(i + 1) };
}

export function remainingMinutes(lockedUntilIso, nowMs) {
  const diff = new Date(lockedUntilIso).getTime() - nowMs;
  return diff <= 0 ? 0 : Math.ceil(diff / 60000);
}
