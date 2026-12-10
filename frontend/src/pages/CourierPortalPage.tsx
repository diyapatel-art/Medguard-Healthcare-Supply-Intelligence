import React, { useCallback, useEffect, useState } from 'react';
import { Check, MapPin, Navigation, PackageCheck, RefreshCw, ShieldAlert, X } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { medguardApi } from '../api/medguardApi';
import { AppShell } from '../components/layout/AppShell';
import { PipBanner } from '../components/mascot/PipBanner';
import { NetworkMap2D } from '../components/ui/NetworkMap2D';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/ui/StatePanels';
import { StatusBadge } from '../components/ui/StatusBadge';
import type { CourierJob, Facility } from '../types/api';

const DELIVERY_STEPS = ['ACCEPTED', 'PICKED_UP', 'IN_TRANSIT', 'DELIVERED'] as const;

export function CourierPortalPage() {
  const [offers, setOffers] = useState<CourierJob[]>([]);
  const [myJobs, setMyJobs] = useState<CourierJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [otpInput, setOtpInput] = useState('');
  const [reasonInput, setReasonInput] = useState('');
  const [busyJobId, setBusyJobId] = useState<number | null>(null);

  const loadCourierData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [offerList, myList] = await Promise.all([
        medguardApi.listCourierOffers(),
        medguardApi.listMyCourierJobs(),
      ]);
      setOffers(offerList);
      setMyJobs(myList);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load courier dispatch jobs.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadCourierData();
  }, [loadCourierData]);

  const activeJob = myJobs.find((j) => ['ACCEPTED', 'PICKED_UP', 'IN_TRANSIT'].includes(j.status)) || null;
  const historyJobs = myJobs.filter((j) => !['ACCEPTED', 'PICKED_UP', 'IN_TRANSIT'].includes(j.status));

  const runAction = async (jobId: number, fn: () => Promise<unknown>, successText: string) => {
    setBusyJobId(jobId);
    setStatusMsg(null);
    try {
      await fn();
      setStatusMsg({ kind: 'ok', text: successText });
      setOtpInput('');
      setReasonInput('');
      await loadCourierData();
    } catch (err) {
      setStatusMsg({
        kind: 'err',
        text: err instanceof ApiClientError ? err.message : 'Action failed.',
      });
    } finally {
      setBusyJobId(null);
    }
  };

  const handleConfirmOtp = (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeJob) return;
    runAction(
      activeJob.id,
      () => medguardApi.confirmDeliveryOtp(activeJob.id, otpInput.trim()),
      `Your transfer has been successfully completed and verified (${activeJob.job_code}).`,
    );
  };

  const assignedMapFacilities: Facility[] =
    activeJob &&
    activeJob.pickup_latitude !== null &&
    activeJob.pickup_longitude !== null &&
    activeJob.destination_latitude !== null &&
    activeJob.destination_longitude !== null
      ? [
          {
            id: 1,
            facility_code: 'PICKUP',
            name: activeJob.pickup_facility_name || 'Pickup Facility',
            facility_type: 'WAREHOUSE',
            district: 'Assigned Route',
            region_zone: activeJob.pickup_zone,
            address_summary: activeJob.pickup_address || '',
            latitude: activeJob.pickup_latitude,
            longitude: activeJob.pickup_longitude,
            cold_chain_capable: activeJob.requires_cold_chain,
            storage_capacity_units: 0,
            is_synthetic_demo: true,
            is_active: true,
          },
          {
            id: 2,
            facility_code: 'DROP',
            name: activeJob.destination_facility_name || 'Destination Facility',
            facility_type: 'PHC',
            district: 'Assigned Route',
            region_zone: activeJob.destination_zone,
            address_summary: activeJob.destination_address || '',
            latitude: activeJob.destination_latitude,
            longitude: activeJob.destination_longitude,
            cold_chain_capable: activeJob.requires_cold_chain,
            storage_capacity_units: 0,
            is_synthetic_demo: true,
            is_active: true,
          },
        ]
      : [];

  const pipTitle = activeJob
    ? activeJob.status === 'ACCEPTED'
      ? 'Assignment confirmed — proceed to pickup facility.'
      : activeJob.status === 'PICKED_UP'
        ? 'Cargo collected — tap Mark In Transit as you depart.'
        : 'At destination? Ask the pharmacist for the 6-digit OTP.'
    : offers.length > 0
      ? `${offers.length} eligible delivery ${offers.length === 1 ? 'offer awaits' : 'offers await'} your response.`
      : 'No open delivery offers right now.';

  const pipMessage = activeJob
    ? `Delivering ${activeJob.package_units} ${activeJob.unit} of ${activeJob.medicine_name}. Exact facility addresses are unlocked for this assigned job.`
    : 'Privacy guard active: only approximate pickup and destination zones are visible until you accept a delivery offer.';

  const currentStepIdx = activeJob ? DELIVERY_STEPS.indexOf(activeJob.status as typeof DELIVERY_STEPS[number]) : -1;

  return (
    <AppShell title="Courier Dispatch Portal">
      <div style={{ maxWidth: '680px', width: '100%', marginInline: 'auto', display: 'flex', flexDirection: 'column', gap: '1.35rem' }}>
        <PipBanner
          mood={statusMsg?.kind === 'ok' ? 'celebrating' : activeJob ? 'guiding' : 'happy'}
          eyebrow="PIP · Courier Companion"
          title={pipTitle}
          message={pipMessage}
          size="sm"
          action={
            <button type="button" className="btn btn-secondary btn-sm" onClick={loadCourierData}>
              <RefreshCw size={15} aria-hidden="true" />
              <span>Refresh</span>
            </button>
          }
        />

        {statusMsg && (
          <div
            role="status"
            aria-live="polite"
            className="card"
            style={{
              borderColor: statusMsg.kind === 'ok' ? 'var(--status-healthy-border)' : 'var(--status-critical-border)',
              background: statusMsg.kind === 'ok' ? 'var(--status-healthy-bg)' : 'var(--status-critical-bg)',
              color: statusMsg.kind === 'ok' ? 'var(--status-healthy-fg)' : 'var(--status-critical-fg)',
            }}
          >
            {statusMsg.text}
          </div>
        )}

        {loading && <LoadingPanel label="Checking delivery offers and active route..." />}
        {error && <ErrorPanel message={error} onRetry={loadCourierData} />}

        {!loading && !error && activeJob && (
          <section className="card" style={{ borderColor: 'var(--accent-teal-deep)', display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
            <div className="card-header" style={{ marginBottom: 0 }}>
              <div>
                <span className="badge badge-info" style={{ marginBottom: '0.4rem' }}>Active Assignment</span>
                <h2 style={{ fontSize: '1.22rem' }}>
                  {activeJob.medicine_name} ({activeJob.package_units} {activeJob.unit})
                </h2>
                <div className="mono field-hint">{activeJob.job_code} · {activeJob.storage_requirement}</div>
              </div>
              <StatusBadge status={activeJob.status} />
            </div>

            {/* 4-Step Visual Progress Bar */}
            <ol
              aria-label="Delivery progress"
              style={{
                listStyle: 'none',
                margin: 0,
                padding: '0.85rem',
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-surface)',
                display: 'grid',
                gridTemplateColumns: 'repeat(4, 1fr)',
                gap: '0.45rem',
                textAlign: 'center',
              }}
            >
              {DELIVERY_STEPS.map((step, idx) => {
                const done = idx <= currentStepIdx;
                return (
                  <li key={step} style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', alignItems: 'center' }}>
                    <div
                      style={{
                        width: '100%',
                        height: '6px',
                        borderRadius: '999px',
                        background: done ? 'var(--accent-sage-deep)' : 'var(--bg-muted)',
                      }}
                    />
                    <span style={{ fontSize: '0.72rem', fontWeight: done ? 700 : 500, color: done ? 'var(--accent-sage-deep)' : 'var(--text-muted)' }}>
                      {step.replace('_', ' ')}
                    </span>
                  </li>
                );
              })}
            </ol>

            {/* Pickup & Destination Cards */}
            <div className="grid-2" style={{ gap: '0.85rem' }}>
              <div className="card-ivory" style={{ padding: '1rem' }}>
                <div className="kpi-label">1. Pickup Location</div>
                <div style={{ fontWeight: 700, marginTop: '0.25rem' }}>{activeJob.pickup_facility_name}</div>
                <div className="field-hint">{activeJob.pickup_address}</div>
              </div>
              <div className="card-ivory" style={{ padding: '1rem' }}>
                <div className="kpi-label">2. Destination Handover</div>
                <div style={{ fontWeight: 700, marginTop: '0.25rem' }}>{activeJob.destination_facility_name}</div>
                <div className="field-hint">{activeJob.destination_address}</div>
              </div>
            </div>

            {assignedMapFacilities.length === 2 && (
              <NetworkMap2D
                facilities={assignedMapFacilities}
                routes={[{ fromFacilityId: 1, toFacilityId: 2, label: 'Assigned Corridor', color: '#3d6d67' }]}
                height="220px"
              />
            )}

            {/* Touch-Friendly Controls */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              {activeJob.status === 'ACCEPTED' && (
                <>
                  <button
                    type="button"
                    className="btn btn-primary btn-lg"
                    disabled={busyJobId === activeJob.id}
                    onClick={() =>
                      runAction(activeJob.id, () => medguardApi.pickupDelivery(activeJob.id), 'Pickup confirmed.')
                    }
                  >
                    <PackageCheck size={19} aria-hidden="true" />
                    <span>Confirm Medicine Pickup</span>
                  </button>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <input
                      aria-label="Cancellation reason"
                      className="input"
                      style={{ flex: '1 1 200px' }}
                      placeholder="Cancellation reason (if unable to pick up)"
                      value={reasonInput}
                      onChange={(e) => setReasonInput(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={busyJobId === activeJob.id || reasonInput.trim().length < 3}
                      onClick={() =>
                        runAction(
                          activeJob.id,
                          () => medguardApi.cancelDelivery(activeJob.id, reasonInput.trim()),
                          'Assignment cancelled and returned to dispatch pool.',
                        )
                      }
                    >
                      Cancel Assignment
                    </button>
                  </div>
                </>
              )}

              {activeJob.status === 'PICKED_UP' && (
                <button
                  type="button"
                  className="btn btn-primary btn-lg"
                  disabled={busyJobId === activeJob.id}
                  onClick={() =>
                    runAction(activeJob.id, () => medguardApi.inTransitDelivery(activeJob.id), 'Marked In Transit.')
                  }
                >
                  <Navigation size={19} aria-hidden="true" />
                  <span>Mark In Transit</span>
                </button>
              )}

              {['PICKED_UP', 'IN_TRANSIT'].includes(activeJob.status) && (
                <form onSubmit={handleConfirmOtp} className="form-grid" style={{ paddingTop: '0.85rem', borderTop: '1px solid var(--border-subtle)' }}>
                  <div className="form-field">
                    <label htmlFor="courier-otp">Receiving Pharmacist Handover OTP</label>
                    <input
                      id="courier-otp"
                      type="text"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      pattern="\d{4,12}"
                      required
                      className="input mono"
                      style={{ fontSize: '1.25rem', letterSpacing: '0.18em', textAlign: 'center' }}
                      placeholder="Enter 6-digit OTP"
                      value={otpInput}
                      onChange={(e) => setOtpInput(e.target.value)}
                    />
                  </div>
                  <button type="submit" className="btn btn-primary btn-lg" disabled={busyJobId === activeJob.id}>
                    <Check size={19} aria-hidden="true" />
                    <span>Verify OTP &amp; Complete Delivery</span>
                  </button>

                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginTop: '0.25rem' }}>
                    <input
                      aria-label="Delivery failure reason"
                      className="input"
                      style={{ flex: '1 1 200px' }}
                      placeholder="Report issue (e.g., road blocked)"
                      value={reasonInput}
                      onChange={(e) => setReasonInput(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={busyJobId === activeJob.id || reasonInput.trim().length < 3}
                      onClick={() =>
                        runAction(
                          activeJob.id,
                          () => medguardApi.failDelivery(activeJob.id, reasonInput.trim()),
                          'Delivery marked as FAILED for admin reassignment.',
                        )
                      }
                    >
                      <ShieldAlert size={16} aria-hidden="true" />
                      <span>Report Failed</span>
                    </button>
                  </div>
                </form>
              )}

              {activeJob.events.length > 0 && (
                <div className="card-ivory" style={{ padding: '0.9rem 1rem' }}>
                  <h3 style={{ fontSize: '0.9rem', marginBottom: '0.45rem' }}>Status Timeline</h3>
                  <ul style={{ margin: 0, paddingLeft: '1.15rem', fontSize: '0.84rem', color: 'var(--text-secondary)' }}>
                    {activeJob.events.map((ev) => (
                      <li key={ev.id}>
                        <span className="mono">{ev.event_type}</span> — {ev.notes}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </section>
        )}

        {!loading && !error && !activeJob && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <h2 style={{ fontSize: '1.15rem' }}>Eligible Delivery Offers ({offers.length})</h2>
            {offers.length === 0 ? (
              <EmptyPanel
                title="No eligible delivery offers available"
                description="When an approved transfer matches your vehicle capacity and handling certification, an offer will appear here."
              />
            ) : (
              offers.map((offer) => (
                <article key={offer.id} className="card card-interactive">
                  <div className="card-header">
                    <div>
                      <div className="mono field-hint">{offer.job_code}</div>
                      <h3 style={{ fontSize: '1.12rem', marginTop: '0.2rem' }}>
                        {offer.medicine_name} · {offer.package_units} {offer.unit}
                      </h3>
                    </div>
                    <StatusBadge status={offer.requires_cold_chain ? 'COLD_CHAIN' : 'AMBIENT'} />
                  </div>

                  <div className="card-ivory" style={{ padding: '0.9rem 1rem', marginBottom: '1rem' }}>
                    <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                      <MapPin size={15} aria-hidden="true" style={{ color: 'var(--accent-teal-deep)' }} />
                      <span>Approx. Corridor: {offer.pickup_zone} → {offer.destination_zone}</span>
                    </div>
                    <div className="field-hint" style={{ marginTop: '0.25rem' }}>
                      {offer.estimated_distance_km} km · Est. {offer.estimated_travel_minutes} min · Pickup ~{offer.pickup_distance_from_courier_km} km away
                    </div>
                  </div>

                  <div style={{ display: 'flex', gap: '0.7rem', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-lg"
                      style={{ flex: 1 }}
                      disabled={busyJobId === offer.id}
                      onClick={() =>
                        runAction(offer.id, () => medguardApi.acceptOffer(offer.id), `Accepted delivery ${offer.job_code}. Exact addresses unlocked.`)
                      }
                    >
                      <Check size={18} aria-hidden="true" />
                      <span>Accept Offer</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-lg"
                      disabled={busyJobId === offer.id}
                      onClick={() =>
                        runAction(offer.id, () => medguardApi.rejectOffer(offer.id, 'Declined by courier'), `Declined ${offer.job_code}.`)
                      }
                    >
                      <X size={18} aria-hidden="true" />
                      <span>Decline</span>
                    </button>
                  </div>
                </article>
              ))
            )}
          </section>
        )}

        {!loading && !error && historyJobs.length > 0 && (
          <section className="card">
            <h2 style={{ fontSize: '1.1rem', marginBottom: '0.85rem' }}>Completed &amp; Past Deliveries</h2>
            <div className="table-wrap">
              <table className="data-table">
                <caption>Courier delivery history</caption>
                <thead>
                  <tr>
                    <th scope="col">Job</th>
                    <th scope="col">Cargo</th>
                    <th scope="col">Route</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {historyJobs.map((j) => (
                    <tr key={j.id}>
                      <td className="mono">{j.job_code}</td>
                      <td>{j.medicine_name} ({j.package_units})</td>
                      <td>{j.pickup_facility_name || j.pickup_zone} → {j.destination_facility_name || j.destination_zone}</td>
                      <td><StatusBadge status={j.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    </AppShell>
  );
}
