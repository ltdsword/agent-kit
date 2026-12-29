import { describe, expect, it } from 'vitest';
import { timeLeft } from './time';

describe('timeLeft', () => {
  const now = Date.parse('2026-10-28T08:00:00.000Z');

  it('rounds down to hours and minutes', () => {
    expect(timeLeft(now + 5 * 60 * 60_000 + 59 * 60_000, now)).toBe('due in 5h');
    expect(timeLeft(now + 12 * 60_000 + 59_000, now)).toBe('due in 12m');
  });

  it('shows due now under a minute before and after the deadline', () => {
    expect(timeLeft(now + 59_999, now)).toBe('due now');
    expect(timeLeft(now - 1, now)).toBe('due now');
  });
});
