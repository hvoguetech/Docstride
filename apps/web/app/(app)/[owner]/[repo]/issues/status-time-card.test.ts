import { describe, expect, it } from 'vitest';
import { shortDuration } from './status-time-card';

describe('shortDuration', () => {
  it('uses the largest whole unit, days up to two weeks', () => {
    expect(shortDuration(13)).toBe('13s');
    expect(shortDuration(4 * 60 + 5)).toBe('4m');
    expect(shortDuration(4 * 3600 + 10)).toBe('4h');
    expect(shortDuration(2 * 86400 + 3600)).toBe('2d');
    expect(shortDuration(13 * 86400)).toBe('13d');
    expect(shortDuration(15 * 86400)).toBe('2w');
    expect(shortDuration(42 * 86400)).toBe('6w');
    expect(shortDuration(-5)).toBe('0s');
  });
});
