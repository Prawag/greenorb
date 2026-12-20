import { describe, expect, it, vi } from 'vitest';

vi.mock('../components/Earth.jsx', () => ({ default: () => null }));
const { buildPlaces, sectorCounts } = await import('./Home.jsx');

const co = (slug, extra) => ({ slug, name: slug, country: 'India', lat: 19, lng: 72, scope1: 100, scope2: 50, open_flags: 0, open_material_flags: 0, disclosure_score: 60, ...extra });

describe('map places', () => {
  it('groups companies by the city in their filing, by country when only that is known, alone when a reviewer placed them', () => {
    const places = buildPlaces([
      co('a', { location_precision: 'city', hq_city: 'Mumbai', hq_state: 'Maharashtra' }),
      co('b', { location_precision: 'city', hq_city: 'Mumbai', hq_state: 'Maharashtra', open_flags: 2, open_material_flags: 1 }),
      co('c', { location_precision: 'city', hq_city: 'Pune', hq_state: 'Maharashtra' }),
      co('d', { location_precision: 'country' }), co('e', { location_precision: 'country' }),
      co('f', { location_precision: 'exact' }),
    ]);
    const by = Object.fromEntries(places.map((p) => [p.label, p]));
    expect(Object.keys(by).sort()).toEqual(['India', 'Mumbai', 'Pune', 'f']);
    expect(by.Mumbai).toMatchObject({ count: 2, total: 300, open: 2, withMaterial: 1, city: 'Mumbai', exact: true });
    expect(by.India).toMatchObject({ count: 2, exact: false, city: null });
    expect(by.f.count).toBe(1);
  });
  it('counts companies per sector, largest first', () => {
    expect(sectorCounts([co('a', { sector: 'Metals' }), co('b', { sector: 'Power' }), co('c', { sector: 'Metals' }), co('d', { sector: null })]))
      .toEqual([{ sector: 'Metals', n: 2 }, { sector: 'Power', n: 1 }, { sector: 'Unclassified', n: 1 }]);
  });
});
