import { describe, expect, it, vi } from 'vitest';

vi.mock('../components/Earth.jsx', () => ({ default: () => null }));
const { MEASURES, coverageRows, buildPlaces, cellFor, clusterPlaces, measureOf, sectorCounts, sortPlaces } = await import('./Home.jsx');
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
  it('sums emissions but takes the median of intensity, and sizes markers by the chosen measure', () => {
    const cs = [co('a', { scope3: 10, intensity_ghg: 4 }), co('b', { scope3: 30, intensity_ghg: 10 }), co('c', { intensity_ghg: 6 }), co('d', {})];
    expect(measureOf(cs, 's12')).toBe(600);
    expect(measureOf(cs, 's3')).toBe(40);
    expect(measureOf(cs, 'intensity')).toBe(6);
    expect(measureOf([co('x', { scope1: null, scope2: null })], 's12')).toBeNull();
    const city = (slug, extra) => co(slug, { location_precision: 'city', hq_city: 'Pune', hq_state: 'Maharashtra', ...extra });
    const [pune] = buildPlaces([city('a', { intensity_ghg: 4 }), city('b', { intensity_ghg: 8 })], 'intensity');
    expect(pune).toMatchObject({ measure: 6, measureUnit: MEASURES.intensity.unit, withMeasure: 2, total: 300 });
    expect(placeStyle(pune, 'emissions', 6).value).toBe('6 t per ₹ crore');
    expect(placeStyle({ ...pune, measure: null }, 'emissions', 6)).toMatchObject({ value: 'no figure', size: 6 });
    expect(placeStyle({ total: 1500 }, 'emissions', 1500).value).toBe('1,500 t');
  });
  it('sorts the place table by any column', () => {
    const ps = [{ key: '1', label: 'Pune', count: 2, measure: 5, open: 0, score: 70, assuredPct: 50 }, { key: '2', label: 'Agra', count: 9, measure: null, open: 3, score: null, assuredPct: 0 },
      { key: '3', label: 'Mumbai', count: 4, measure: 50, open: 1, score: 40, assuredPct: 100 }];
    expect(sortPlaces(ps).map((p) => p.label)).toEqual(['Mumbai', 'Pune', 'Agra']);
    expect(sortPlaces(ps, 'place').map((p) => p.label)).toEqual(['Agra', 'Mumbai', 'Pune']);
    expect(sortPlaces(ps, 'companies')[0].label).toBe('Agra');
    expect(sortPlaces(ps, 'assured')[0].label).toBe('Mumbai');
  });
  it('turns coverage counts into shares of the companies with figures', () => {
    const rows = coverageRows({ companies: 200, scope1: 190, scope2: 180, scope3: 50, energy: 160, water: 150, waste: 120, assured: 30 });
    expect(rows.map((r) => [r.label, r.pct])).toEqual([['Scope 1', 95], ['Scope 2', 90], ['Scope 3', 25], ['Energy', 80], ['Water', 75], ['Waste', 60], ['Assured data', 15]]);
    expect(coverageRows({ companies: 0 })).toEqual([]);
    expect(coverageRows(undefined)).toEqual([]);
  });
});
