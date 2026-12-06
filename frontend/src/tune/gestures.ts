/** How far a finger travels to mean a swipe, and how far it may stray and still tap. */
export const SWIPE = 50;
export const TAP = 10;

/** -1 or 1 for a sideways swipe (back or forward), otherwise 0. */
export function swiped(dx: number, dy: number): -1 | 0 | 1 {
  if (Math.abs(dx) <= SWIPE || Math.abs(dx) <= Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}
