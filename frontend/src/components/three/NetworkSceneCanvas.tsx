import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { Html, Line, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import type { Facility } from '../../types/api';

export interface RouteFlow3D {
  id: string;
  fromFacilityId: number;
  toFacilityId: number;
  label: string;
  kind: 'ACTIVE_TRANSFER' | 'REDISTRIBUTION' | 'DISRUPTED';
}

export interface NetworkSceneProps {
  facilities: Facility[];
  riskByFacilityId: Record<number, string>;
  routes: RouteFlow3D[];
  selectedFacilityId: number | null;
  onSelectFacility: (facilityId: number) => void;
  highlightedFacilityIds: Set<number>;
  disruptedFacilityId?: number | null;
  reducedMotion: boolean;
}

const RISK_HEX: Record<string, string> = {
  CRITICAL: '#b83c34',
  DISRUPTED: '#b83c34',
  HIGH: '#c86d51',
  MODERATE: '#c48a28',
  LOW: '#4c6b4e',
};

function projectTo3D(facilities: Facility[]): Map<number, [number, number, number]> {
  const map = new Map<number, [number, number, number]>();
  if (facilities.length === 0) return map;

  const avgLat = facilities.reduce((s, f) => s + f.latitude, 0) / facilities.length;
  const avgLon = facilities.reduce((s, f) => s + f.longitude, 0) / facilities.length;

  facilities.forEach((f) => {
    const x = (f.longitude - avgLon) * 75;
    const z = -(f.latitude - avgLat) * 75;
    const y = f.facility_type === 'WAREHOUSE' ? 0.85 : f.facility_type === 'DISTRICT_HOSPITAL' ? 0.55 : 0.3;
    map.set(f.id, [x, y, z]);
  });
  return map;
}

function FacilityNode({
  facility,
  position,
  risk,
  selected,
  highlighted,
  disrupted,
  onSelect,
  reducedMotion,
}: {
  facility: Facility;
  position: [number, number, number];
  risk: string;
  selected: boolean;
  highlighted: boolean;
  disrupted: boolean;
  onSelect: () => void;
  reducedMotion: boolean;
}) {
  const ringRef = useRef<THREE.Mesh>(null);
  const color = disrupted ? '#b83c34' : RISK_HEX[risk] || '#4c6b4e';
  const isCritical = risk === 'CRITICAL' || risk === 'DISRUPTED' || disrupted;

  useFrame(({ clock }) => {
    if (reducedMotion || !ringRef.current) return;
    if (isCritical || selected) {
      const pulse = 1 + Math.sin(clock.getElapsedTime() * 3.0) * 0.14;
      ringRef.current.scale.set(pulse, pulse, 1);
    }
  });

  const scale = facility.facility_type === 'WAREHOUSE' ? 0.65 : facility.facility_type === 'DISTRICT_HOSPITAL' ? 0.52 : 0.4;

  return (
    <group position={position}>
      <mesh ref={ringRef} rotation={[-Math.PI / 2, 0, 0]} position={[0, -position[1] + 0.03, 0]}>
        <ringGeometry args={[scale * 1.15, scale * 1.5, 24]} />
        <meshBasicMaterial color={color} transparent opacity={selected || isCritical ? 0.85 : 0.42} side={THREE.DoubleSide} />
      </mesh>

      <mesh
        onClick={(e) => {
          e.stopPropagation();
          onSelect();
        }}
        onPointerOver={() => {
          document.body.style.cursor = 'pointer';
        }}
        onPointerOut={() => {
          document.body.style.cursor = 'auto';
        }}
      >
        {facility.facility_type === 'WAREHOUSE' ? (
          <octahedronGeometry args={[scale, 0]} />
        ) : facility.facility_type === 'DISTRICT_HOSPITAL' ? (
          <cylinderGeometry args={[scale * 0.72, scale * 0.86, scale * 1.6, 16]} />
        ) : (
          <sphereGeometry args={[scale, 20, 20]} />
        )}
        <meshStandardMaterial
          color={color}
          emissive={color}
          emissiveIntensity={selected ? 0.35 : highlighted ? 0.2 : 0.06}
          roughness={0.35}
          metalness={0.12}
        />
      </mesh>

      {selected && (
        <mesh>
          <sphereGeometry args={[scale * 1.45, 16, 16]} />
          <meshBasicMaterial color="#3d6d67" wireframe transparent opacity={0.5} />
        </mesh>
      )}

      <Html
        position={[0, scale + 0.48, 0]}
        center
        distanceFactor={14}
        zIndexRange={[10, 1]}
        style={{ pointerEvents: 'none' }}
      >
        <div
          style={{
            background: selected ? '#4c6b4e' : '#fbf9f4',
            color: selected ? '#ffffff' : '#343b35',
            border: `1.5px solid ${selected ? '#3d583f' : color}`,
            borderRadius: '8px',
            padding: '3px 8px',
            fontSize: '11px',
            fontWeight: 700,
            whiteSpace: 'nowrap',
            boxShadow: '0 4px 14px rgba(52,59,53,0.16)',
          }}
        >
          {facility.facility_code} · {disrupted ? 'OFFLINE' : risk}
        </div>
      </Html>
    </group>
  );
}

function AnimatedRouteArc({
  start,
  end,
  kind,
  reducedMotion,
}: {
  start: [number, number, number];
  end: [number, number, number];
  kind: RouteFlow3D['kind'];
  reducedMotion: boolean;
}) {
  const packetRef = useRef<THREE.Mesh>(null);

  const { curve, points } = useMemo(() => {
    const s = new THREE.Vector3(...start);
    const e = new THREE.Vector3(...end);
    const mid = s.clone().add(e).multiplyScalar(0.5);
    mid.y += Math.max(1.25, s.distanceTo(e) * 0.26);
    const bezier = new THREE.QuadraticBezierCurve3(s, mid, e);
    return { curve: bezier, points: bezier.getPoints(28) };
  }, [start, end]);

  useFrame(({ clock }) => {
    if (reducedMotion || !packetRef.current || kind === 'DISRUPTED') return;
    const t = (clock.getElapsedTime() * 0.35) % 1;
    const pos = curve.getPoint(t);
    packetRef.current.position.copy(pos);
  });

  const color = kind === 'DISRUPTED' ? '#b83c34' : kind === 'ACTIVE_TRANSFER' ? '#3d6d67' : '#4c6b4e';

  return (
    <group>
      <Line
        points={points}
        color={color}
        lineWidth={kind === 'DISRUPTED' ? 2 : 2.8}
        dashed={kind === 'DISRUPTED'}
        dashSize={0.35}
        gapSize={0.2}
      />
      {kind !== 'DISRUPTED' && !reducedMotion && (
        <mesh ref={packetRef}>
          <sphereGeometry args={[0.16, 12, 12]} />
          <meshStandardMaterial color="#ffffff" emissive={color} emissiveIntensity={0.45} />
        </mesh>
      )}
    </group>
  );
}

export default function NetworkSceneCanvas({
  facilities,
  riskByFacilityId,
  routes,
  selectedFacilityId,
  onSelectFacility,
  highlightedFacilityIds,
  disruptedFacilityId,
  reducedMotion,
}: NetworkSceneProps) {
  const positions = useMemo(() => projectTo3D(facilities), [facilities]);
  const containerRef = useRef<HTMLDivElement>(null);
  const [isInView, setIsInView] = useState(true);
  const [isTabVisible, setIsTabVisible] = useState(
    () => typeof document === 'undefined' || document.visibilityState !== 'hidden',
  );

  useEffect(() => {
    const handleVisibility = () => {
      setIsTabVisible(document.visibilityState !== 'hidden');
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => document.removeEventListener('visibilitychange', handleVisibility);
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]) setIsInView(entries[0].isIntersecting);
      },
      { threshold: 0.05 },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const hasLiveAnimation = !reducedMotion && isInView && isTabVisible && routes.some((r) => r.kind !== 'DISRUPTED');

  return (
    <div
      ref={containerRef}
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        overflow: 'hidden',
        zIndex: 1,
        isolation: 'isolate',
      }}
    >
      <Canvas
        camera={{ position: [0, 9.5, 13.5], fov: 45 }}
        dpr={[1, 1.75]}
        frameloop={hasLiveAnimation ? 'always' : 'demand'}
        style={{ width: '100%', height: '100%', borderRadius: 'var(--radius-md)' }}
      >
      <color attach="background" args={['#ede5d6']} />
      <hemisphereLight args={['#ffffff', '#d8cfbe', 0.95]} />
      <directionalLight position={[10, 16, 10]} intensity={1.0} />
      <directionalLight position={[-8, 8, -8]} intensity={0.35} color="#76a6a0" />

      <gridHelper args={[24, 24, '#c3b8a3', '#ddd4c2']} position={[0, 0, 0]} />

      {routes.map((route) => {
        const s = positions.get(route.fromFacilityId);
        const e = positions.get(route.toFacilityId);
        if (!s || !e) return null;
        return <AnimatedRouteArc key={route.id} start={s} end={e} kind={route.kind} reducedMotion={reducedMotion} />;
      })}

      {facilities.map((fac) => {
        const pos = positions.get(fac.id);
        if (!pos) return null;
        return (
          <FacilityNode
            key={fac.id}
            facility={fac}
            position={pos}
            risk={riskByFacilityId[fac.id] || 'LOW'}
            selected={selectedFacilityId === fac.id}
            highlighted={highlightedFacilityIds.has(fac.id)}
            disrupted={disruptedFacilityId === fac.id}
            onSelect={() => onSelectFacility(fac.id)}
            reducedMotion={reducedMotion}
          />
        );
      })}

      <OrbitControls enableDamping dampingFactor={0.08} maxPolarAngle={Math.PI / 2.15} minDistance={4} maxDistance={28} />
      </Canvas>
    </div>
  );
}
