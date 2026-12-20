import { describe, expect, it, vi } from 'vitest';

vi.mock('../components/Earth.jsx', () => ({ default: () => null }));
const { buildPlaces, cellFor, clusterPlaces, sectorCounts } = await import('./Home.jsx');
const { placeStyle } = await import('../components/places.js');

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
  it('merges nearby cities into one marker when zoomed out, and never merges country markers', () => {
    const city = (slug, name, lat, lng, extra) => co(slug, { location_precision: 'city', hq_city: name, hq_state: 'S', lat, lng, ...extra });
    const places = buildPlaces([city('a', 'Mumbai', 19.07, 72.88), city('b', 'Mumbai', 19.07, 72.88), city('c', 'Thane', 19.2, 72.96, { assurance_level: 'limited' }),
      city('d', 'Chennai', 13.08, 80.27), co('e', { location_precision: 'country', lat: 19.1, lng: 72.9 })]);
    expect(clusterPlaces(places, 0)).toBe(places);
    const far = clusterPlaces(places, cellFor(2.05));
    const merged = far.find((p) => p.cluster);
    expect(merged).toMatchObject({ label: 'Mumbai +1', count: 3, cities: ['Mumbai', 'Thane'], total: 450, assured: 1, assuredPct: 33 });
    expect(merged.lat).toBeCloseTo((19.07 * 2 + 19.2) / 3, 5);
    expect(far.map((p) => p.label).sort()).toEqual(['Chennai', 'India', 'Mumbai +1']);
    expect([cellFor(2.05), cellFor(1.5), cellFor(0.8), cellFor(0.3)]).toEqual([8, 4, 2, 0]);
    expect(placeStyle(merged, 'assurance', 1)).toEqual({ color: '#f2b54d', value: '1 of 3 assured' });
  });
});
