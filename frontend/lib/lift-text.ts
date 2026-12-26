/** A lift as text. No imports, so it is tested without a browser. The same rule as in the e-commerce demo. */

/** Below this a lift is shown with two significant digits: "0.0052", never "0.0". */
const SMALL = 0.05;

export function liftText(lift: number, decimals: number): string {
  if (!(lift > 0 && lift < SMALL)) return lift.toFixed(decimals);
  return lift.toFixed(Math.min(100, 1 - Math.floor(Math.log10(lift))));
}

/**
 * Format a lift for display. Shared because the multiplication chain in
 * WhyCards prints the same numbers as the cards above it, and two copies
 * of these rules drifted: a lift of 28.29 showed as "28×" on the card and
 * "28.3" in the chain, one line apart.
 */
export function formatLift(value: number): string {
  if (value < 10) return liftText(value, 1);
  return Math.round(value).toString();
}
