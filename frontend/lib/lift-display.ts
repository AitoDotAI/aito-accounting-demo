import { liftText } from "./lift-text.ts";

// How the CFO view shows a `_relate` lift in "Unusual this month".
//
// Antti, 23.12.2026: a lift will count as unusual when its 95% interval
// excludes 1 (_relate's liftInterval, opt-in, not yet released). Until
// then, a lift this close to 1 is greyed so it does not read as a finding.
// The band is an interim display rule, not a test of significance.

export const NEAR_ONE = { low: 0.8, high: 1.25 };

export function isNearOne(lift: number): boolean {
  return lift >= NEAR_ONE.low && lift <= NEAR_ONE.high;
}

// Two decimals, as the backend rounds the lift: to one decimal a lift of
// 0.78 read "×0.8", the band's edge, while being shown bold as outside it.
export function liftLabel(lift: number): string {
  return `×${liftText(lift, 2)}`;
}
