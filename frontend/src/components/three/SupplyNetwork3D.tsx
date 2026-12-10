import React, { Suspense, lazy, useEffect, useState } from 'react';
import type { NetworkSceneProps } from './NetworkSceneCanvas';
import { NetworkMap2D } from '../ui/NetworkMap2D';
import type { Facility } from '../../types/api';

const LazyNetworkSceneCanvas = lazy(() => import('./NetworkSceneCanvas'));

function detectWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return Boolean(window.WebGLRenderingContext && (canvas.getContext('webgl2') || canvas.getContext('webgl')));
  } catch {
    return false;
  }
}

class WebGLErrorBoundary extends React.Component<
  { fallback: React.ReactNode; children: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: { fallback: React.ReactNode; children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

interface SupplyNetwork3DProps extends NetworkSceneProps {
  facilities: Facility[];
  height?: string;
}

export function SupplyNetwork3D({ height = '450px', ...props }: SupplyNetwork3DProps) {
  const [webglReady, setWebglReady] = useState<boolean>(() => detectWebGL());
  const [prefer2DMode, setPrefer2DMode] = useState<boolean>(false);

  useEffect(() => {
    setWebglReady(detectWebGL());
  }, []);

  const mapFallback = (
    <NetworkMap2D
      facilities={props.facilities}
      riskByFacilityId={props.riskByFacilityId}
      routes={props.routes.map((r) => ({
        fromFacilityId: r.fromFacilityId,
        toFacilityId: r.toFacilityId,
        label: r.label,
        color: r.kind === 'DISRUPTED' ? '#b83c34' : r.kind === 'ACTIVE_TRANSFER' ? '#3d6d67' : '#4c6b4e',
      }))}
      selectedFacilityId={props.selectedFacilityId}
      onSelectFacility={props.onSelectFacility}
      height={height}
    />
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.6rem' }}>
        <div className="field-hint">
          {webglReady && !prefer2DMode
            ? 'Interactive 3D Studio View — Drag to orbit, scroll to zoom, click any facility to inspect.'
            : !webglReady
              ? 'WebGL unavailable — Accessible 2D OpenStreetMap fallback active. Click any facility to inspect.'
              : 'Accessible 2D OpenStreetMap View — Click any facility marker to inspect.'}
        </div>
        {webglReady && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setPrefer2DMode((v) => !v)}
            aria-pressed={prefer2DMode}
          >
            {prefer2DMode ? 'Switch to 3D View' : 'Switch to 2D Accessible Map'}
          </button>
        )}
      </div>

      {!webglReady || prefer2DMode ? (
        mapFallback
      ) : (
        <div
          style={{
            height,
            width: '100%',
            borderRadius: 'var(--radius-md)',
            border: '1px solid var(--border-subtle)',
            overflow: 'hidden',
            background: '#ede5d6',
          }}
          role="region"
          aria-label="Interactive 3D healthcare supply network topology"
        >
          <WebGLErrorBoundary fallback={mapFallback}>
            <Suspense
              fallback={
                <div style={{ height: '100%', display: 'grid', placeItems: 'center', color: 'var(--text-muted)' }}>
                  Loading 3D supply network visualization...
                </div>
              }
            >
              <LazyNetworkSceneCanvas {...props} />
            </Suspense>
          </WebGLErrorBoundary>
        </div>
      )}
    </div>
  );
}
