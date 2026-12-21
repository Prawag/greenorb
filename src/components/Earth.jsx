import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Globe from 'react-globe.gl';
import { MeshPhongMaterial } from 'three';
import { C, placeStyle } from './places.js';
import { isNarrow } from '../hooks/useNarrow.js';

// On a phone only this many of the largest places carry a label; the rest are dots until tapped,
// so the labels of a crowded region (Europe, the Gulf) no longer pile on top of each other.
export const PHONE_LABELS = 6;

/* ── Globe ─────────────────────────────────────────────────────────── */
export default function Earth({ places, layer, selected, onSelect, onAltitude }) {
  const wrap = useRef(null);
  const globe = useRef(null);
  const [size, setSize] = useState(null);
  const [ready, setReady] = useState(false);
  const sizeOf = (p) => (p.measure === undefined ? p.total : p.measure) || 0;
  const maxTotal = Math.max(0, ...places.map(sizeOf));
  // Slightly muted, green-leaning earth so the glass panels and markers read on top of it.
  const material = useMemo(() => new MeshPhongMaterial({ color: '#8da386', shininess: 4 }), []);

  useEffect(() => {
    const el = wrap.current;
    const ro = new ResizeObserver(([e]) => setSize({ w: Math.round(e.contentRect.width), h: Math.round(e.contentRect.height) }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const onReady = useCallback(() => {
    const g = globe.current;
    if (!g) return;
    g.pointOfView({ lat: 24, lng: 60, altitude: 2.05 }, 0);
    // Phones have 3x screens; 1.5x is visually the same for a soft globe and much cheaper to draw.
    g.renderer().setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    const c = g.controls();
    c.autoRotate = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    c.autoRotateSpeed = 0.28;
    c.enableDamping = true;
    c.minDistance = 160;
    c.maxDistance = 520;
    setReady(true);
  }, []);

  useEffect(() => {
    const g = globe.current;
    if (!g || !ready) return;
    const c = g.controls();
    if (selected) {
      c.autoRotate = false;
      g.pointOfView({ lat: selected.lat, lng: selected.lng, altitude: 1.55 }, 900);
    } else if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      c.autoRotate = true;
    }
  }, [selected, ready]);

  // New marker elements whenever the layer or the selection changes (there are only a few dozen).
  const markers = useMemo(() => {
    const labelled = isNarrow() ? new Set([...places].sort((a, b) => sizeOf(b) - sizeOf(a)).slice(0, PHONE_LABELS).map((p) => p.key)) : null;
    return places.map((p) => {
      const st = placeStyle(p, layer, maxTotal);
      const small = labelled ? !labelled.has(p.key) : p.count < 2 && sizeOf(p) < maxTotal * 0.02;
      return { ...p, st, on: selected?.key === p.key, small };
    });
  }, [places, layer, selected, maxTotal]);

  const makeEl = useCallback(
    (d) => {
      const el = document.createElement('button');
      el.type = 'button';
      el.className = `marker${d.on ? ' on' : ''}${d.small && !d.on ? ' small' : ''}`;
      el.style.setProperty('--c', d.st.color);
      el.setAttribute('aria-label', `${d.label}: ${d.count} compan${d.count === 1 ? 'y' : 'ies'}, ${d.st.value}`);
      const dot = document.createElement('span');
      dot.className = 'marker-dot';
      if (d.st.size) { dot.style.width = `${d.st.size}px`; dot.style.height = `${d.st.size}px`; }
      const lab = document.createElement('span');
      lab.className = 'marker-label';
      lab.textContent = d.label;
      const v = document.createElement('span');
      v.textContent = `  ${d.st.value}`;
      lab.appendChild(v);
      el.append(dot, lab);
      el.style.border = '0';
      el.style.background = 'none';
      el.style.padding = '0';
      el.onclick = (e) => { e.stopPropagation(); onSelect(d.key); };
      return el;
    },
    [onSelect],
  );

  return (
    <div className={`home-globe${ready ? ' ready' : ''}`} ref={wrap}>
      {size && (
        <Globe
          ref={globe}
          width={size.w}
          height={size.h}
          backgroundColor="rgba(0,0,0,0)"
          globeMaterial={material}
          globeImageUrl="/textures/earth-day.webp"
          bumpImageUrl="/textures/earth-topology.webp"
          atmosphereColor="#a8e07c"
          atmosphereAltitude={0.17}
          onGlobeReady={onReady}
          htmlElementsData={markers}
          htmlLat="lat"
          htmlLng="lng"
          htmlAltitude={0.012}
          htmlElement={makeEl}
          htmlTransitionDuration={0}
          htmlElementVisibilityModifier={(el, visible) => { el.style.opacity = visible ? 1 : 0; el.style.pointerEvents = visible ? 'auto' : 'none'; }}
          ringsData={selected ? [selected] : []}
          ringLat="lat"
          ringLng="lng"
          ringColor={() => (t) => `rgba(198,243,107,${1 - t})`}
          ringMaxRadius={4.5}
          ringPropagationSpeed={2.2}
          ringRepeatPeriod={1100}
          onGlobeClick={() => onSelect(null)}
          onZoom={(pov) => onAltitude?.(pov.altitude)}
        />
      )}
    </div>
  );
}

