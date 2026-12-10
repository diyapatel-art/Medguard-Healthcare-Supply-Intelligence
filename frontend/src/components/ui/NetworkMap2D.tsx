import { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type { Facility } from '../../types/api';

interface RouteOverlay {
  fromFacilityId: number;
  toFacilityId: number;
  label: string;
  color?: string;
}

interface NetworkMap2DProps {
  facilities: Facility[];
  riskByFacilityId?: Record<number, string>;
  routes?: RouteOverlay[];
  selectedFacilityId?: number | null;
  onSelectFacility?: (facilityId: number) => void;
  height?: string;
}

const RISK_COLORS: Record<string, string> = {
  CRITICAL: '#b83c34',
  DISRUPTED: '#b83c34',
  HIGH: '#c86d51',
  MODERATE: '#c48a28',
  LOW: '#4c6b4e',
};

export function NetworkMap2D({
  facilities,
  riskByFacilityId = {},
  routes = [],
  selectedFacilityId,
  onSelectFacility,
  height = '360px',
}: NetworkMap2DProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || facilities.length === 0) return;

    if (mapRef.current) {
      mapRef.current.remove();
      mapRef.current = null;
    }

    const avgLat = facilities.reduce((s, f) => s + f.latitude, 0) / facilities.length;
    const avgLon = facilities.reduce((s, f) => s + f.longitude, 0) / facilities.length;

    const map = L.map(el, {
      center: [avgLat, avgLon],
      zoom: 11,
      scrollWheelZoom: false,
    });
    mapRef.current = map;

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 18,
    }).addTo(map);

    const byId = new Map(facilities.map((f) => [f.id, f]));

    routes.forEach((r) => {
      const src = byId.get(r.fromFacilityId);
      const dst = byId.get(r.toFacilityId);
      if (!src || !dst) return;
      L.polyline(
        [
          [src.latitude, src.longitude],
          [dst.latitude, dst.longitude],
        ],
        {
          color: r.color || '#3d6d67',
          weight: 3.5,
          dashArray: '6 6',
          opacity: 0.9,
        },
      )
        .bindTooltip(r.label)
        .addTo(map);
    });

    facilities.forEach((fac) => {
      const risk = riskByFacilityId[fac.id] || 'LOW';
      const fill = RISK_COLORS[risk] || '#4c6b4e';
      const isSelected = fac.id === selectedFacilityId;

      const marker = L.circleMarker([fac.latitude, fac.longitude], {
        radius: isSelected ? 12 : fac.facility_type === 'WAREHOUSE' ? 11 : 8,
        color: isSelected ? '#343b35' : '#fbf9f4',
        weight: isSelected ? 3 : 2.5,
        fillColor: fill,
        fillOpacity: 0.94,
      }).addTo(map);

      marker.bindPopup(
        `<div style="font-family:Inter,sans-serif;color:#343b35;"><strong>${fac.name}</strong><br/>Type: ${fac.facility_type}<br/>Zone: ${fac.region_zone}<br/>Risk: ${risk}<br/>Cold Chain: ${fac.cold_chain_capable ? 'Yes' : 'No'}</div>`,
      );
      marker.on('click', () => {
        if (onSelectFacility) onSelectFacility(fac.id);
      });
    });

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, [facilities, riskByFacilityId, routes, selectedFacilityId, onSelectFacility]);

  return (
    <div>
      <div
        ref={containerRef}
        style={{
          height,
          width: '100%',
          borderRadius: 'var(--radius-md)',
          border: '1px solid var(--border-subtle)',
          zIndex: 1,
        }}
        role="region"
        aria-label="Geographic healthcare supply network map (synthetic coordinates)"
      />
      <p className="field-hint" style={{ marginTop: '0.55rem' }}>
        Synthetic regional demonstration coordinates on OpenStreetMap. Click any facility marker to inspect its readiness.
      </p>
    </div>
  );
}
