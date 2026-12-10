"""Phase 1: Predictive Stockout Intelligence.

Uses transparent statistical forecasting (mean daily consumption, sample standard
deviation, supplier lead time, statistical safety buffer, and scheduled incoming stock)
over ONLY Truth-Engine-verified inventory.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
import statistics
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.facility import HealthcareFacility, Supplier
from app.models.inventory import ConsumptionHistory, InventoryRecord, InventoryTransaction
from app.models.medicine import Medicine
from app.models.operations import ProcurementOrder, TransferRequest
from app.services.truth_engine import (
    _ensure_aware_utc,
    compute_record_confirmed_transferable,
    get_confirmed_transferable_stock,
)


Z_SCORE_95 = 1.65  # ~95% single-sided cycle service level multiplier
DEFAULT_LEAD_TIME_DAYS = 5
DEFAULT_SUPPLIER_RELIABILITY = 0.90
SIMULATION_HORIZON_DAYS = 60

# Calibrated Milestone 4.1 / 4.4 statistical parameters (never tuned on held-out sets)
MIN_RELIABLE_OBSERVED_DAYS = 3
RECENT_SHIFT_BLEND = 0.70
DOWNWARD_SHIFT_BLEND = 0.70
LEAD_TIME_ALERT_BUFFER_DAYS = 2.0
SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD = 0.88


@dataclass
class StockoutBatchContext:
    """Prefetched lookup tables eliminating N+1 queries in network-wide stockout/simulation sweeps."""

    today: date
    now: datetime
    inventory_by_pair: dict[tuple[int, int], list[InventoryRecord]]
    consumption_by_pair: dict[tuple[int, int], list[tuple[date, int]]]
    proc_orders_by_pair: dict[tuple[int, int], list[ProcurementOrder]]
    inbound_transfers_by_pair: dict[tuple[int, int], list[TransferRequest]]
    receipt_tx_by_pair: dict[tuple[int, int], list[InventoryTransaction]]
    suppliers_by_id: dict[int, Supplier]
    min_lead_ambient: int
    min_rel_ambient: float
    min_lead_cold_chain: int
    min_rel_cold_chain: float


def build_stockout_batch_context(
    db: Session,
    *,
    reference_now: Optional[datetime] = None,
    window_days: int = 30,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
) -> StockoutBatchContext:
    """Prefetch inventory, 30-day consumption, open orders, transfers, and suppliers in 5 bulk queries."""
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = now.date()
    cutoff = today - timedelta(days=window_days)

    inv_stmt = select(InventoryRecord).options(joinedload(InventoryRecord.batch))
    if facility_id is not None:
        inv_stmt = inv_stmt.where(InventoryRecord.facility_id == facility_id)
    if medicine_id is not None:
        inv_stmt = inv_stmt.where(InventoryRecord.medicine_id == medicine_id)
    inv_by_pair: dict[tuple[int, int], list[InventoryRecord]] = {}
    for rec in db.execute(inv_stmt).scalars().all():
        inv_by_pair.setdefault((rec.facility_id, rec.medicine_id), []).append(rec)

    cons_stmt = (
        select(
            ConsumptionHistory.facility_id,
            ConsumptionHistory.medicine_id,
            ConsumptionHistory.usage_date,
            ConsumptionHistory.quantity_consumed,
        )
        .where(
            ConsumptionHistory.usage_date >= cutoff,
            ConsumptionHistory.usage_date <= today,
        )
        .order_by(ConsumptionHistory.usage_date.asc())
    )
    if facility_id is not None:
        cons_stmt = cons_stmt.where(ConsumptionHistory.facility_id == facility_id)
    if medicine_id is not None:
        cons_stmt = cons_stmt.where(ConsumptionHistory.medicine_id == medicine_id)
    cons_by_pair: dict[tuple[int, int], list[tuple[date, int]]] = {}
    for fid, mid, udate, qty in db.execute(cons_stmt).all():
        cons_by_pair.setdefault((fid, mid), []).append((udate, qty))

    po_stmt = (
        select(ProcurementOrder)
        .where(ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED", "CANCELLED"]))
        .order_by(ProcurementOrder.expected_delivery_at.asc())
    )
    if facility_id is not None:
        po_stmt = po_stmt.where(ProcurementOrder.facility_id == facility_id)
    if medicine_id is not None:
        po_stmt = po_stmt.where(ProcurementOrder.medicine_id == medicine_id)
    po_by_pair: dict[tuple[int, int], list[ProcurementOrder]] = {}
    for po in db.execute(po_stmt).scalars().all():
        po_by_pair.setdefault((po.facility_id, po.medicine_id), []).append(po)

    tr_stmt = select(TransferRequest).where(
        TransferRequest.status.in_(["APPROVED", "DISPATCHED", "PICKED_UP", "IN_TRANSIT"])
    )
    if facility_id is not None:
        tr_stmt = tr_stmt.where(TransferRequest.destination_facility_id == facility_id)
    if medicine_id is not None:
        tr_stmt = tr_stmt.where(TransferRequest.medicine_id == medicine_id)
    tr_by_pair: dict[tuple[int, int], list[TransferRequest]] = {}
    for tr in db.execute(tr_stmt).scalars().all():
        tr_by_pair.setdefault((tr.destination_facility_id, tr.medicine_id), []).append(tr)

    tx_stmt = select(InventoryTransaction).where(InventoryTransaction.transaction_type == "RECEIPT")
    if facility_id is not None:
        tx_stmt = tx_stmt.where(InventoryTransaction.facility_id == facility_id)
    if medicine_id is not None:
        tx_stmt = tx_stmt.where(InventoryTransaction.medicine_id == medicine_id)
    tx_by_pair: dict[tuple[int, int], list[InventoryTransaction]] = {}
    for tx in db.execute(tx_stmt).scalars().all():
        tx_by_pair.setdefault((tx.facility_id, tx.medicine_id), []).append(tx)

    all_suppliers = db.execute(select(Supplier).order_by(Supplier.average_lead_time_days.asc())).scalars().all()
    suppliers_by_id = {s.id: s for s in all_suppliers}
    active_sups = [s for s in all_suppliers if s.is_active]
    cold_sups = [s for s in active_sups if s.supports_cold_chain]
    min_lead_ambient = max(1, active_sups[0].average_lead_time_days) if active_sups else DEFAULT_LEAD_TIME_DAYS
    min_rel_ambient = active_sups[0].reliability_score if active_sups else DEFAULT_SUPPLIER_RELIABILITY
    min_lead_cold = max(1, cold_sups[0].average_lead_time_days) if cold_sups else DEFAULT_LEAD_TIME_DAYS
    min_rel_cold = cold_sups[0].reliability_score if cold_sups else DEFAULT_SUPPLIER_RELIABILITY

    return StockoutBatchContext(
        today=today,
        now=now,
        inventory_by_pair=inv_by_pair,
        consumption_by_pair=cons_by_pair,
        proc_orders_by_pair=po_by_pair,
        inbound_transfers_by_pair=tr_by_pair,
        receipt_tx_by_pair=tx_by_pair,
        suppliers_by_id=suppliers_by_id,
        min_lead_ambient=min_lead_ambient,
        min_rel_ambient=min_rel_ambient,
        min_lead_cold_chain=min_lead_cold,
        min_rel_cold_chain=min_rel_cold,
    )


@dataclass(frozen=True)
class ConsumptionStats:
    days_observed: int
    logged_event_days: int
    total_consumed: int
    avg_daily_consumption: float
    demand_std_dev: float
    demand_cv: float
    zero_demand_fraction: float = 0.0
    recent_7d_avg: float = 0.0
    regime_shift_detected: bool = False
    sustained_reduction_detected: bool = False
    reporting_status: str = "COMPLETE"
    missing_reporting_days: int = 0
    trailing_gap_days: int = 0
    max_internal_gap_days: int = 0
    has_explicit_zero_rows: bool = False


def _stats_from_dated_rows(
    dated_rows: list[tuple[date, int]],
    *,
    today: date,
    window_days: int = 30,
    min_verification_age_days: Optional[int] = None,
    max_verification_age_days: Optional[int] = None,
    excluded_unverified: int = 0,
) -> ConsumptionStats:
    """Compute demand statistics while distinguishing genuine zero-demand days from missing reporting gaps."""
    if not dated_rows:
        return ConsumptionStats(
            days_observed=0,
            logged_event_days=0,
            total_consumed=0,
            avg_daily_consumption=0.0,
            demand_std_dev=0.0,
            demand_cv=0.0,
            reporting_status="INSUFFICIENT",
        )

    date_totals: dict[date, int] = {}
    has_explicit_zeros = False
    for udate, qty in dated_rows:
        if qty == 0:
            has_explicit_zeros = True
        date_totals[udate] = date_totals.get(udate, 0) + qty

    min_d = min(date_totals.keys())
    max_d = max(date_totals.keys())
    cutoff = today - timedelta(days=window_days)
    start_d = max(min_d, cutoff)
    full_end = today if max_d == today else max(max_d, today - timedelta(days=1))
    if (full_end - start_d).days + 1 > window_days:
        start_d = full_end - timedelta(days=window_days - 1)

    window_dates = sorted(d for d in date_totals.keys() if start_d <= d <= full_end)
    if not window_dates:
        return ConsumptionStats(
            days_observed=0,
            logged_event_days=0,
            total_consumed=0,
            avg_daily_consumption=0.0,
            demand_std_dev=0.0,
            demand_cv=0.0,
            reporting_status="INSUFFICIENT",
        )

    trailing_gap_days = max(0, (today - max_d).days)
    max_internal_gap_days = max(
        ((window_dates[i + 1] - window_dates[i]).days - 1 for i in range(len(window_dates) - 1)),
        default=0,
    )
    full_span_days = (full_end - start_d).days + 1
    unlogged_days = max(0, full_span_days - len(window_dates))

    partial_inventory_update = (
        min_verification_age_days is not None
        and max_verification_age_days is not None
        and (max_verification_age_days - min_verification_age_days) >= 5
    ) or (excluded_unverified > 0 and max_verification_age_days is not None and max_verification_age_days >= 5)

    outage_detected = trailing_gap_days >= 7 and not has_explicit_zeros
    delayed_sync_detected = (
        min_verification_age_days is not None
        and not has_explicit_zeros
        and (
            (min_verification_age_days >= 5 and unlogged_days >= 3)
            or (min_verification_age_days >= 7 and trailing_gap_days >= 2)
        )
    )
    internal_blackout_detected = max_internal_gap_days >= 7 and not has_explicit_zeros
    partial_gap_detected = (
        partial_inventory_update
        and not has_explicit_zeros
        and (
            (len(window_dates) >= 5 and max_internal_gap_days == 0 and trailing_gap_days >= 3)
            or (min_verification_age_days is not None and min_verification_age_days >= 3 and unlogged_days >= 3)
        )
    )

    has_missing_reporting_gap = (
        outage_detected or delayed_sync_detected or internal_blackout_detected or partial_gap_detected
    )

    if outage_detected:
        reporting_status = "REPORTING_OUTAGE"
    elif delayed_sync_detected:
        reporting_status = "DELAYED_SYNC"
    elif partial_gap_detected:
        reporting_status = "PARTIAL_REPORTING"
    elif internal_blackout_detected:
        reporting_status = "MISSING_REPORTING_DAYS"
    else:
        reporting_status = "COMPLETE"

    if has_missing_reporting_gap:
        # Never pad unconfirmed reporting outages/blackouts with synthetic zeros.
        series = [date_totals[d] for d in window_dates]
        missing_reporting_days = unlogged_days
    else:
        series = []
        cur = start_d
        while cur <= full_end:
            series.append(date_totals.get(cur, 0))
            cur += timedelta(days=1)
        missing_reporting_days = 0

    n = len(series)
    total = sum(series)
    mean_val = total / n
    std_val = statistics.stdev(series) if n >= 2 else 0.0
    cv_val = (std_val / mean_val) if mean_val > 0 else 0.0
    zero_frac = sum(1 for v in series if v == 0) / n

    if reporting_status == "COMPLETE" and zero_frac >= 0.45:
        reporting_status = "INTERMITTENT"

    recent_slice = series[-7:]
    recent_7d_avg = sum(recent_slice) / len(recent_slice)
    regime_shift = False
    sustained_reduction = False
    forecast_rate = mean_val
    if n >= 10 and zero_frac < 0.45 and mean_val > 0:
        if recent_7d_avg >= mean_val * 1.25 and (recent_7d_avg - mean_val) >= 0.4 * std_val:
            forecast_rate = ((1.0 - RECENT_SHIFT_BLEND) * mean_val) + (RECENT_SHIFT_BLEND * recent_7d_avg)
            regime_shift = True
        elif (
            not has_missing_reporting_gap
            and n >= 14
            and trailing_gap_days <= 1
            and (min_verification_age_days is None or min_verification_age_days <= 3)
            and recent_7d_avg <= mean_val * 0.65
            and max(series[-5:]) <= mean_val * 0.75
            and (sum(series[-3:]) / len(series[-3:])) <= recent_7d_avg * 1.20
        ):
            # Verified sustained downward shift without rebound or reporting gap
            forecast_rate = ((1.0 - DOWNWARD_SHIFT_BLEND) * mean_val) + (DOWNWARD_SHIFT_BLEND * recent_7d_avg)
            sustained_reduction = True

    return ConsumptionStats(
        days_observed=n,
        logged_event_days=len(window_dates),
        total_consumed=total,
        avg_daily_consumption=round(forecast_rate, 2),
        demand_std_dev=round(std_val, 2),
        demand_cv=round(cv_val, 3),
        zero_demand_fraction=round(zero_frac, 3),
        recent_7d_avg=round(recent_7d_avg, 2),
        regime_shift_detected=regime_shift,
        sustained_reduction_detected=sustained_reduction,
        reporting_status=reporting_status,
        missing_reporting_days=missing_reporting_days,
        trailing_gap_days=trailing_gap_days,
        max_internal_gap_days=max_internal_gap_days,
        has_explicit_zero_rows=has_explicit_zeros,
    )


def get_consumption_stats(
    db: Session,
    facility_id: int,
    medicine_id: int,
    *,
    window_days: int = 30,
    reference_today: Optional[date] = None,
    min_verification_age_days: Optional[int] = None,
    max_verification_age_days: Optional[int] = None,
    excluded_unverified: int = 0,
) -> ConsumptionStats:
    """Compute transparent mean, sample std dev, reporting gap guard, and regime-shift demand baseline."""
    today = reference_today or datetime.now(timezone.utc).date()
    cutoff = today - timedelta(days=window_days)

    rows = db.execute(
        select(ConsumptionHistory.usage_date, ConsumptionHistory.quantity_consumed)
        .where(
            ConsumptionHistory.facility_id == facility_id,
            ConsumptionHistory.medicine_id == medicine_id,
            ConsumptionHistory.usage_date >= cutoff,
            ConsumptionHistory.usage_date <= today,
        )
        .order_by(ConsumptionHistory.usage_date.asc())
    ).all()
    return _stats_from_dated_rows(
        [(ud, q) for ud, q in rows],
        today=today,
        window_days=window_days,
        min_verification_age_days=min_verification_age_days,
        max_verification_age_days=max_verification_age_days,
        excluded_unverified=excluded_unverified,
    )


def _reconcile_incoming_pipeline(
    *,
    today: date,
    proc_orders: list[ProcurementOrder],
    inbound_transfers: list[TransferRequest],
    receipt_txs: list[InventoryTransaction],
    supplier_reliability: float,
) -> dict:
    """Reconcile incoming POs/transfers against receipt transactions without double-counting or masking overdue POs."""
    arrivals_by_day: dict[int, int] = {}
    verified_transit_by_day: dict[int, int] = {}
    external_po_by_day: dict[int, int] = {}
    disclosures: list[dict] = []
    disrupted_flags: list[str] = []
    arrival_dates: list[date] = []
    unshipped_po_total = 0
    overdue_po_total = 0

    for po in proc_orders:
        code_upper = (po.order_code or "").upper()
        received_qty = sum(
            max(0, tx.quantity_delta)
            for tx in receipt_txs
            if code_upper
            and (
                code_upper in (tx.transaction_ref or "").upper()
                or code_upper in (tx.reference_note or "").upper()
            )
        )
        exp_dt = po.expected_delivery_at
        exp_date = exp_dt.date() if exp_dt is not None else None

        if po.status == "CANCELLED":
            disrupted_flags.append("CANCELLED")
            disclosures.append(
                {
                    "order_code": po.order_code,
                    "order_type": "PURCHASE_ORDER",
                    "status": po.status,
                    "ordered_quantity": po.quantity_ordered,
                    "received_quantity": received_qty,
                    "remaining_expected_quantity": 0,
                    "expected_arrival_date": exp_date.isoformat() if exp_date else None,
                    "reliability_tag": "DISRUPTED",
                    "note": "Cancelled purchase order excluded from projected arrivals.",
                }
            )
            continue

        remaining_qty = max(0, po.quantity_ordered - received_qty)
        if received_qty > 0 and remaining_qty == 0:
            disrupted_flags.append("STATUS_CONFLICT_ALREADY_RECEIVED")
            disclosures.append(
                {
                    "order_code": po.order_code,
                    "order_type": "PURCHASE_ORDER",
                    "status": f"{po.status}_RECEIPT_CONFLICT",
                    "ordered_quantity": po.quantity_ordered,
                    "received_quantity": received_qty,
                    "remaining_expected_quantity": 0,
                    "expected_arrival_date": exp_date.isoformat() if exp_date else None,
                    "reliability_tag": "DISRUPTED",
                    "note": f"Receipt transaction(s) already credited {received_qty} units; excluded residual PO to avoid double-counting.",
                }
            )
            continue

        if exp_date is None:
            disrupted_flags.append("MISSING_DELIVERY_INFO")
            disclosures.append(
                {
                    "order_code": po.order_code,
                    "order_type": "PURCHASE_ORDER",
                    "status": po.status,
                    "ordered_quantity": po.quantity_ordered,
                    "received_quantity": received_qty,
                    "remaining_expected_quantity": 0,
                    "expected_arrival_date": None,
                    "reliability_tag": "AT_RISK",
                    "note": "Missing expected delivery date; excluded from baseline projected schedule.",
                }
            )
            continue

        day_offset = (exp_date - today).days
        if day_offset < 0:
            overdue_po_total += remaining_qty
            disrupted_flags.append("OVERDUE_STALE_DELIVERY")
            disclosures.append(
                {
                    "order_code": po.order_code,
                    "order_type": "PURCHASE_ORDER",
                    "status": f"{po.status}_OVERDUE",
                    "ordered_quantity": po.quantity_ordered,
                    "received_quantity": received_qty,
                    "remaining_expected_quantity": remaining_qty,
                    "expected_arrival_date": exp_date.isoformat(),
                    "reliability_tag": "DISRUPTED",
                    "note": f"Delivery expected {-day_offset} day(s) ago with no confirming receipt; excluded from guaranteed arrival credit.",
                }
            )
            continue

        if po.status == "PARTIALLY_FULFILLED" or (received_qty > 0 and remaining_qty > 0):
            disrupted_flags.append("PARTIAL_FULFILLMENT")
            rel_tag = "AT_RISK"
            note = f"Partial fulfillment ({received_qty}/{po.quantity_ordered} received); {remaining_qty} remaining units unconfirmed."
        elif po.status == "IN_TRANSIT":
            rel_tag = "AT_RISK" if supplier_reliability < SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD else "EXPECTED"
            note = "Procurement shipment marked in transit; arrival remains subject to carrier transit."
        else:
            rel_tag = "AT_RISK"
            note = "Unshipped ORDERED purchase order; not physically available until received and verified."

        arrivals_by_day[day_offset] = arrivals_by_day.get(day_offset, 0) + remaining_qty
        external_po_by_day[day_offset] = external_po_by_day.get(day_offset, 0) + remaining_qty
        if po.status == "IN_TRANSIT":
            verified_transit_by_day[day_offset] = verified_transit_by_day.get(day_offset, 0) + remaining_qty
        else:
            unshipped_po_total += remaining_qty
        arrival_dates.append(exp_date)
        disclosures.append(
            {
                "order_code": po.order_code,
                "order_type": "PURCHASE_ORDER",
                "status": po.status,
                "ordered_quantity": po.quantity_ordered,
                "received_quantity": received_qty,
                "remaining_expected_quantity": remaining_qty,
                "expected_arrival_date": exp_date.isoformat(),
                "reliability_tag": rel_tag,
                "note": note,
            }
        )

    for tr in inbound_transfers:
        est_min = tr.estimated_travel_minutes or 60
        day_offset = 0 if est_min <= 480 else 1
        exp_d = today + timedelta(days=day_offset)
        arrivals_by_day[day_offset] = arrivals_by_day.get(day_offset, 0) + tr.quantity_requested
        verified_transit_by_day[day_offset] = verified_transit_by_day.get(day_offset, 0) + tr.quantity_requested
        arrival_dates.append(exp_d)
        disclosures.append(
            {
                "order_code": tr.request_code,
                "order_type": "TRANSFER",
                "status": tr.status,
                "ordered_quantity": tr.quantity_requested,
                "received_quantity": 0,
                "remaining_expected_quantity": tr.quantity_requested,
                "expected_arrival_date": exp_d.isoformat(),
                "reliability_tag": "EXPECTED",
                "note": f"Authorized intra-network transfer ({tr.status}).",
            }
        )

    return {
        "arrivals_by_day": arrivals_by_day,
        "verified_transit_by_day": verified_transit_by_day,
        "external_po_by_day": external_po_by_day,
        "total_incoming": sum(arrivals_by_day.values()),
        "unshipped_po_total": unshipped_po_total,
        "overdue_po_total": overdue_po_total,
        "earliest_arrival_date": min(arrival_dates).isoformat() if arrival_dates else None,
        "disrupted_flags": list(dict.fromkeys(disrupted_flags)),
        "disclosures": disclosures,
    }


def _get_incoming_arrivals(
    db: Session,
    facility_id: int,
    medicine_id: int,
    *,
    reference_now: datetime,
) -> tuple[dict[int, int], int]:
    """Return day_offset -> reconciled incoming_units map and total remaining expected quantity."""
    proc_orders = db.execute(
        select(ProcurementOrder)
        .where(
            ProcurementOrder.facility_id == facility_id,
            ProcurementOrder.medicine_id == medicine_id,
            ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED", "CANCELLED"]),
        )
        .order_by(ProcurementOrder.expected_delivery_at.asc())
    ).scalars().all()
    inbound_transfers = db.execute(
        select(TransferRequest).where(
            TransferRequest.destination_facility_id == facility_id,
            TransferRequest.medicine_id == medicine_id,
            TransferRequest.status.in_(["APPROVED", "DISPATCHED", "PICKED_UP", "IN_TRANSIT"]),
        )
    ).scalars().all()
    receipt_txs = db.execute(
        select(InventoryTransaction).where(
            InventoryTransaction.facility_id == facility_id,
            InventoryTransaction.medicine_id == medicine_id,
            InventoryTransaction.transaction_type == "RECEIPT",
        )
    ).scalars().all()
    pipe = _reconcile_incoming_pipeline(
        today=reference_now.date(),
        proc_orders=proc_orders,
        inbound_transfers=inbound_transfers,
        receipt_txs=receipt_txs,
        supplier_reliability=DEFAULT_SUPPLIER_RELIABILITY,
    )
    return pipe["arrivals_by_day"], pipe["total_incoming"]


def _resolve_supplier_lead_time_and_reliability(
    db: Session,
    facility_id: int,
    medicine: Medicine,
) -> tuple[int, float]:
    """Resolve supplier lead time and reliability score from active PO or compatible supplier."""
    active_po = db.execute(
        select(ProcurementOrder)
        .where(
            ProcurementOrder.facility_id == facility_id,
            ProcurementOrder.medicine_id == medicine.id,
            ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED"]),
        )
        .order_by(ProcurementOrder.expected_delivery_at.asc())
    ).scalars().first()
    if active_po is not None:
        sup = db.execute(select(Supplier).where(Supplier.id == active_po.supplier_id)).scalar_one_or_none()
        if sup is not None:
            return max(1, sup.average_lead_time_days), sup.reliability_score

    sup_stmt = select(Supplier).where(Supplier.is_active.is_(True))
    if medicine.storage_requirement == "COLD_CHAIN":
        sup_stmt = sup_stmt.where(Supplier.supports_cold_chain.is_(True))
    suppliers = db.execute(sup_stmt.order_by(Supplier.average_lead_time_days.asc())).scalars().all()
    if suppliers:
        return max(1, suppliers[0].average_lead_time_days), suppliers[0].reliability_score
    return DEFAULT_LEAD_TIME_DAYS, DEFAULT_SUPPLIER_RELIABILITY


def _resolve_supplier_lead_time(
    db: Session,
    facility_id: int,
    medicine: Medicine,
) -> int:
    lead, _ = _resolve_supplier_lead_time_and_reliability(db, facility_id, medicine)
    return lead


def _simulate_days_until_stockout(
    *,
    starting_stock: int,
    daily_demand: float,
    arrivals_by_day: dict[int, int],
    horizon_days: int = SIMULATION_HORIZON_DAYS,
) -> Optional[float]:
    """Deterministic day-by-day stockout simulation incorporating scheduled incoming arrivals."""
    if daily_demand <= 0:
        return None

    stock = float(starting_stock)
    for day in range(horizon_days):
        stock += float(arrivals_by_day.get(day, 0))
        if stock <= 0:
            return float(day)
        if stock < daily_demand:
            fraction = stock / daily_demand
            return round(day + fraction, 1)
        stock -= daily_demand

    return round(horizon_days + (stock / daily_demand), 1)


def predict_facility_medicine_stockout(
    db: Session,
    *,
    facility: HealthcareFacility,
    medicine: Medicine,
    reference_now: Optional[datetime] = None,
    demand_multiplier: float = 1.0,
    lead_time_override_days: Optional[int] = None,
    exclude_incoming: bool = False,
    context: Optional[StockoutBatchContext] = None,
) -> dict:
    """Compute stockout prediction and transparent explanation for one facility + medicine."""
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    today = now.date()

    if context is not None:
        recs = context.inventory_by_pair.get((facility.id, medicine.id), [])
        total_reported = sum(r.quantity_on_hand for r in recs)
        configured_safety_stock = max((r.safety_stock_level for r in recs), default=0)
        confirmed_stock = sum(
            compute_record_confirmed_transferable(r, reference_now=now, reference_today=today) for r in recs
        )
        excluded_unverified = max(0, total_reported - confirmed_stock)
        ver_ages = [max(0, (now - _ensure_aware_utc(r.last_verified_at)).days) for r in recs]
        min_ver_age = min(ver_ages) if ver_ages else None
        max_ver_age = max(ver_ages) if ver_ages else None
        stats = _stats_from_dated_rows(
            context.consumption_by_pair.get((facility.id, medicine.id), []),
            today=today,
            min_verification_age_days=min_ver_age,
            max_verification_age_days=max_ver_age,
            excluded_unverified=excluded_unverified,
        )
    else:
        stock_summary = get_confirmed_transferable_stock(db, facility.id, medicine.id, reference_now=now)
        confirmed_stock = stock_summary["confirmed_transferable_quantity"]
        total_reported = stock_summary["total_reported_quantity"]
        excluded_unverified = stock_summary["excluded_unverified_quantity"]
        configured_safety_stock = stock_summary["safety_stock_level"]
        ver_rows = db.execute(
            select(InventoryRecord.last_verified_at).where(
                InventoryRecord.facility_id == facility.id,
                InventoryRecord.medicine_id == medicine.id,
            )
        ).scalars().all()
        ver_ages = [max(0, (now - _ensure_aware_utc(lv)).days) for lv in ver_rows if lv is not None]
        min_ver_age = min(ver_ages) if ver_ages else None
        max_ver_age = max(ver_ages) if ver_ages else None
        stats = get_consumption_stats(
            db,
            facility.id,
            medicine.id,
            reference_today=today,
            min_verification_age_days=min_ver_age,
            max_verification_age_days=max_ver_age,
            excluded_unverified=excluded_unverified,
        )

    effective_daily_consumption = round(stats.avg_daily_consumption * demand_multiplier, 2)
    effective_std_dev = round(stats.demand_std_dev * demand_multiplier, 2)

    if context is not None:
        pair_pos = context.proc_orders_by_pair.get((facility.id, medicine.id), [])
        active_pos = [
            po for po in pair_pos if po.status in ("ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED")
        ]
        if active_pos and active_pos[0].supplier_id in context.suppliers_by_id:
            sup_obj = context.suppliers_by_id[active_pos[0].supplier_id]
            base_lead = max(1, sup_obj.average_lead_time_days)
            supplier_reliability = sup_obj.reliability_score
        elif medicine.storage_requirement == "COLD_CHAIN":
            base_lead = context.min_lead_cold_chain
            supplier_reliability = context.min_rel_cold_chain
        else:
            base_lead = context.min_lead_ambient
            supplier_reliability = context.min_rel_ambient
    else:
        base_lead, supplier_reliability = _resolve_supplier_lead_time_and_reliability(db, facility.id, medicine)

    lead_time_days = max(1, lead_time_override_days) if lead_time_override_days is not None else base_lead

    if exclude_incoming:
        pipeline = {
            "arrivals_by_day": {},
            "verified_transit_by_day": {},
            "external_po_by_day": {},
            "total_incoming": 0,
            "unshipped_po_total": 0,
            "overdue_po_total": 0,
            "earliest_arrival_date": None,
            "disrupted_flags": [],
            "disclosures": [],
        }
    elif context is not None:
        pipeline = _reconcile_incoming_pipeline(
            today=today,
            proc_orders=context.proc_orders_by_pair.get((facility.id, medicine.id), []),
            inbound_transfers=context.inbound_transfers_by_pair.get((facility.id, medicine.id), []),
            receipt_txs=context.receipt_tx_by_pair.get((facility.id, medicine.id), []),
            supplier_reliability=supplier_reliability,
        )
    else:
        pair_pos = db.execute(
            select(ProcurementOrder)
            .where(
                ProcurementOrder.facility_id == facility.id,
                ProcurementOrder.medicine_id == medicine.id,
                ProcurementOrder.status.in_(["ORDERED", "IN_TRANSIT", "PARTIALLY_FULFILLED", "CANCELLED"]),
            )
            .order_by(ProcurementOrder.expected_delivery_at.asc())
        ).scalars().all()
        pair_trs = db.execute(
            select(TransferRequest).where(
                TransferRequest.destination_facility_id == facility.id,
                TransferRequest.medicine_id == medicine.id,
                TransferRequest.status.in_(["APPROVED", "DISPATCHED", "PICKED_UP", "IN_TRANSIT"]),
            )
        ).scalars().all()
        pair_txs = db.execute(
            select(InventoryTransaction).where(
                InventoryTransaction.facility_id == facility.id,
                InventoryTransaction.medicine_id == medicine.id,
                InventoryTransaction.transaction_type == "RECEIPT",
            )
        ).scalars().all()
        pipeline = _reconcile_incoming_pipeline(
            today=today,
            proc_orders=pair_pos,
            inbound_transfers=pair_trs,
            receipt_txs=pair_txs,
            supplier_reliability=supplier_reliability,
        )

    arrivals_by_day = pipeline["arrivals_by_day"]
    verified_transit_by_day = pipeline["verified_transit_by_day"]
    external_po_by_day = pipeline["external_po_by_day"]
    incoming_total = pipeline["total_incoming"]
    unshipped_po_total = pipeline["unshipped_po_total"]
    overdue_po_total = pipeline["overdue_po_total"]
    disrupted_flags = pipeline["disrupted_flags"]
    incoming_order_disclosures = pipeline["disclosures"]

    incoming_within_lead_time = sum(
        qty for day_off, qty in arrivals_by_day.items() if day_off <= lead_time_days
    )
    verified_transit_within_lead = sum(
        qty for day_off, qty in verified_transit_by_day.items() if day_off <= lead_time_days
    )

    # Dynamic statistical safety buffer: Z * sigma * sqrt(L)
    statistical_safety_buffer = int(math.ceil(Z_SCORE_95 * effective_std_dev * math.sqrt(lead_time_days)))
    effective_safety_stock = max(configured_safety_stock, statistical_safety_buffer)

    reorder_point = int(math.ceil((effective_daily_consumption * lead_time_days) + effective_safety_stock))

    # Separate Scenario-Free Physical Shelf Runway vs Scheduled-Arrival Projected Runway
    confirmed_stock_runway_days = _simulate_days_until_stockout(
        starting_stock=confirmed_stock,
        daily_demand=effective_daily_consumption,
        arrivals_by_day={},
    )
    transit_covered_runway_days = _simulate_days_until_stockout(
        starting_stock=confirmed_stock,
        daily_demand=effective_daily_consumption,
        arrivals_by_day=verified_transit_by_day,
    )
    projected_runway_days = _simulate_days_until_stockout(
        starting_stock=confirmed_stock,
        daily_demand=effective_daily_consumption,
        arrivals_by_day=arrivals_by_day,
    )
    days_until_stockout = projected_runway_days
    days_without_incoming = confirmed_stock_runway_days

    # Scenario-based procurement projections (strictly labeled as exploratory scenarios, not probabilities)
    procurement_scenarios: list[dict] = []
    if effective_daily_consumption > 0 and (incoming_total > 0 or overdue_po_total > 0 or disrupted_flags):
        delay_shift = max(3, int(round(lead_time_days * 0.75)))
        delayed_arr: dict[int, int] = dict(verified_transit_by_day)
        partial_arr: dict[int, int] = dict(verified_transit_by_day)
        # Re-add IN_TRANSIT external POs shifted by delay or reduced on partial
        for d_off, qty in external_po_by_day.items():
            delayed_arr[d_off + delay_shift] = delayed_arr.get(d_off + delay_shift, 0) + qty
            partial_qty = max(1, int(round(qty * 0.50)))
            partial_arr[d_off] = partial_arr.get(d_off, 0) + partial_qty
        if overdue_po_total > 0:
            delayed_arr[delay_shift] = delayed_arr.get(delay_shift, 0) + overdue_po_total

        delayed_runway = _simulate_days_until_stockout(
            starting_stock=confirmed_stock,
            daily_demand=effective_daily_consumption,
            arrivals_by_day=delayed_arr,
        )
        partial_runway = _simulate_days_until_stockout(
            starting_stock=confirmed_stock,
            daily_demand=effective_daily_consumption,
            arrivals_by_day=partial_arr,
        )
        procurement_scenarios = [
            {
                "scenario_key": "SCHEDULED_ARRIVAL",
                "label": "Scheduled Arrival (Scenario)",
                "expected_supply_units": incoming_total,
                "projected_runway_days": projected_runway_days,
                "note": "Scenario assuming remaining open orders arrive in full on scheduled dates.",
            },
            {
                "scenario_key": "DELAYED_ARRIVAL",
                "label": f"Delayed Arrival (+{delay_shift}d Scenario)",
                "expected_supply_units": incoming_total + overdue_po_total,
                "projected_runway_days": delayed_runway,
                "note": f"Scenario if external POs slip +{delay_shift} days beyond scheduled arrival.",
            },
            {
                "scenario_key": "PARTIAL_FULFILLMENT",
                "label": "Partial Fulfillment (50% Scenario)",
                "expected_supply_units": sum(partial_arr.values()),
                "projected_runway_days": partial_runway,
                "note": "Scenario if external POs deliver only 50% of ordered remaining volume.",
            },
            {
                "scenario_key": "CANCELLATION",
                "label": "PO Cancellation (Shelf-Only Baseline)",
                "expected_supply_units": sum(verified_transit_by_day.values()),
                "projected_runway_days": transit_covered_runway_days,
                "note": "Scenario if unreceived external POs fail to arrive.",
            },
        ]

    # Expected shortage quantity based on physically available + confirmed transit (never hiding behind unshipped POs)
    expected_shortage_quantity: Optional[int]
    if effective_daily_consumption <= 0:
        expected_shortage_quantity = None if confirmed_stock > 0 else 0
    else:
        projected_need_over_lead = (effective_daily_consumption * lead_time_days) + effective_safety_stock
        dependable_supply = confirmed_stock + verified_transit_within_lead
        expected_shortage_quantity = max(0, int(math.ceil(projected_need_over_lead - dependable_supply)))

    # Data reliability & uncertainty assessment
    has_reporting_gap = stats.reporting_status in {
        "REPORTING_OUTAGE",
        "DELAYED_SYNC",
        "MISSING_REPORTING_DAYS",
        "PARTIAL_REPORTING",
    }
    if stats.days_observed < MIN_RELIABLE_OBSERVED_DAYS or effective_daily_consumption <= 0:
        data_reliability = "INSUFFICIENT" if stats.days_observed < MIN_RELIABLE_OBSERVED_DAYS else "NO_BURN"
    elif stats.reporting_status == "DELAYED_SYNC":
        data_reliability = "DELAYED_SYNC"
    elif has_reporting_gap:
        data_reliability = "REPORTING_GAP"
    elif stats.days_observed < 7:
        data_reliability = "LOW_SAMPLE"
    elif stats.zero_demand_fraction >= 0.45:
        data_reliability = "INTERMITTENT"
    else:
        data_reliability = "RELIABLE"

    cv_extra_buffer = 1.0 if stats.demand_cv >= 0.35 else 0.0
    high_horizon = float(lead_time_days) + LEAD_TIME_ALERT_BUFFER_DAYS + cv_extra_buffer

    unshipped_po_exposure = (
        unshipped_po_total > 0
        and not exclude_incoming
        and transit_covered_runway_days is not None
        and transit_covered_runway_days <= high_horizon
    )
    has_active_po_disruption = bool(
        set(disrupted_flags) & {"OVERDUE_STALE_DELIVERY", "PARTIAL_FULFILLMENT", "STATUS_CONFLICT_ALREADY_RECEIVED", "MISSING_DELIVERY_INFO"}
    ) or (
        "CANCELLED" in disrupted_flags
        and transit_covered_runway_days is not None
        and transit_covered_runway_days <= high_horizon
    )

    if not incoming_order_disclosures:
        incoming_supply_status = "NONE"
    elif disrupted_flags:
        incoming_supply_status = "DISRUPTED"
    elif unshipped_po_exposure or (
        incoming_total > 0 and supplier_reliability < SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD
    ):
        incoming_supply_status = "AT_RISK"
    else:
        incoming_supply_status = "EXPECTED"

    high_uncertainty = (
        stats.days_observed < 7
        or has_reporting_gap
        or (stats.trailing_gap_days >= 5 and not stats.has_explicit_zero_rows)
        or stats.demand_cv >= 0.45
        or (incoming_total > 0 and supplier_reliability < SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD)
        or unshipped_po_exposure
        or has_active_po_disruption
        or stats.regime_shift_detected
        or stats.sustained_reduction_detected
    )
    uncertainty_level = "HIGH" if high_uncertainty else ("MODERATE" if stats.demand_cv >= 0.25 else "LOW")

    # Risk classification with explicit rationale (CRITICAL, HIGH, MODERATE, INSUFFICIENT_DATA, LOW)
    contributing_factors: list[str] = []
    if excluded_unverified > 0:
        contributing_factors.append(
            f"{excluded_unverified} reported units were excluded by the Inventory Truth Engine (unverified/stale/invalid/quarantined)."
        )
    if incoming_total > 0 and not exclude_incoming:
        contributing_factors.append(
            f"{incoming_total} expected incoming units ({incoming_within_lead_time} scheduled within {lead_time_days}d lead time; supply status: {incoming_supply_status})."
        )
    if incoming_total > 0 and supplier_reliability < SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD:
        contributing_factors.append(
            f"Contextual supplier reliability note: vendor score {supplier_reliability:.0%} (< {SUPPLIER_RELIABILITY_FRAGILITY_THRESHOLD:.0%}); treat unreceived deliveries as uncertain."
        )
    for d_flag in disrupted_flags:
        contributing_factors.append(f"Procurement disruption flag detected: {d_flag}.")
    if stats.regime_shift_detected:
        contributing_factors.append(
            f"Recent 7-day demand surge ({stats.recent_7d_avg}/day) weighted at {int(RECENT_SHIFT_BLEND * 100)}% against active average."
        )
    elif stats.sustained_reduction_detected:
        contributing_factors.append(
            f"Sustained 7-day demand reduction ({stats.recent_7d_avg}/day vs prior higher mean) confirmed across active daily logs and fresh inventory verification."
        )
    if has_reporting_gap:
        contributing_factors.append(
            f"Reporting reliability warning ({stats.reporting_status}): {stats.missing_reporting_days} unlogged day(s) "
            f"(trailing gap {stats.trailing_gap_days}d, max internal gap {stats.max_internal_gap_days}d) were excluded from zero-padding "
            f"because neither explicit zero-demand logs nor fresh shelf verification confirmed zero consumption."
        )
    elif stats.days_observed > 0 and stats.logged_event_days < stats.days_observed:
        contributing_factors.append(
            f"Padded {stats.days_observed - stats.logged_event_days} confirmed zero-demand day(s) across {stats.days_observed}-day calendar span."
        )
    if stats.demand_cv >= 0.35:
        contributing_factors.append(
            f"High demand variability detected (CV={stats.demand_cv}, std_dev={effective_std_dev}/day), increasing safety buffer to {effective_safety_stock} units."
        )

    if confirmed_stock == 0 and (effective_daily_consumption > 0 or stats.days_observed == 0):
        risk_category = "CRITICAL"
        contributing_factors.append("Confirmed available physical stock is 0 units; immediate replenishment required.")
    elif stats.days_observed < MIN_RELIABLE_OBSERVED_DAYS or effective_daily_consumption <= 0:
        risk_category = "INSUFFICIENT_DATA"
        projected_runway_days = None if effective_daily_consumption <= 0 else projected_runway_days
        days_until_stockout = projected_runway_days
        contributing_factors.append(
            f"Only {stats.days_observed} calendar days of consumption history observed (minimum {MIN_RELIABLE_OBSERVED_DAYS} required); exposing high uncertainty instead of assuming LOW risk."
        )
    else:
        contributing_factors.append(
            f"Confirmed shelf runway: {confirmed_stock_runway_days}d | Projected runway (with scheduled orders): {projected_runway_days}d "
            f"(active burn {effective_daily_consumption} {medicine.unit}/day, lead {lead_time_days}d)."
        )
        assert days_until_stockout is not None
        assert transit_covered_runway_days is not None

        if (
            days_until_stockout <= 3.0
            or (transit_covered_runway_days <= 3.0 and verified_transit_by_day.get(0, 0) == 0 and unshipped_po_total == 0)
            or (
                configured_safety_stock > 0
                and confirmed_stock < configured_safety_stock * 0.5
                and verified_transit_within_lead == 0
                and incoming_within_lead_time == 0
            )
        ):
            risk_category = "CRITICAL"
            contributing_factors.append(
                f"Confirmed stock ({confirmed_stock}) leaves {transit_covered_runway_days}d dependable runway, below critical 3-day emergency threshold."
            )
        elif (
            days_until_stockout <= high_horizon
            or transit_covered_runway_days <= high_horizon
            or confirmed_stock <= effective_safety_stock
            or has_active_po_disruption
        ):
            risk_category = "HIGH"
            if unshipped_po_exposure:
                contributing_factors.append(
                    f"Unreceived ORDERED procurement dependency: confirmed/in-transit cover is {transit_covered_runway_days}d (<= {high_horizon}d window); scheduled order is not yet verified in physical transit."
                )
            elif has_active_po_disruption:
                contributing_factors.append(
                    f"Active procurement disruption ({', '.join(disrupted_flags)}) leaves physical/transit buffer exposed."
                )
            else:
                contributing_factors.append(
                    f"Runway ({transit_covered_runway_days}d dependable / {days_until_stockout}d projected) is within lead-time uncertainty window ({high_horizon}d) or safety stock ({effective_safety_stock})."
                )
        elif days_until_stockout <= float(lead_time_days * 2 + LEAD_TIME_ALERT_BUFFER_DAYS) or confirmed_stock <= reorder_point:
            risk_category = "MODERATE"
            contributing_factors.append(
                f"Confirmed stock ({confirmed_stock}) has crossed reorder point ({reorder_point} units) and requires replenishment planning."
            )
        else:
            risk_category = "LOW"
            contributing_factors.append(
                f"Confirmed stock ({confirmed_stock}) comfortably exceeds reorder point ({reorder_point}) with {confirmed_stock_runway_days}d physical runway."
            )

    recommended_order_qty = max(0, reorder_point + int(math.ceil(effective_daily_consumption * 7)) - (confirmed_stock + incoming_total))

    return {
        "facility_id": facility.id,
        "facility_code": facility.facility_code,
        "facility_name": facility.name,
        "medicine_id": medicine.id,
        "medicine_code": medicine.medicine_code,
        "medicine_name": medicine.name,
        "unit": medicine.unit,
        "storage_requirement": medicine.storage_requirement,
        "total_reported_quantity": total_reported,
        "confirmed_available_quantity": confirmed_stock,
        "excluded_unverified_quantity": excluded_unverified,
        "incoming_stock_quantity": incoming_total,
        "expected_incoming_quantity": incoming_total,
        "expected_arrival_date": pipeline["earliest_arrival_date"],
        "projected_stock_position": confirmed_stock + incoming_total,
        "incoming_within_lead_time": incoming_within_lead_time,
        "incoming_supply_status": incoming_supply_status,
        "incoming_order_disclosures": incoming_order_disclosures,
        "procurement_scenarios": procurement_scenarios,
        "configured_safety_stock": configured_safety_stock,
        "effective_safety_stock": effective_safety_stock,
        "avg_daily_consumption": effective_daily_consumption,
        "demand_std_dev": effective_std_dev,
        "demand_cv": stats.demand_cv,
        "days_observed": stats.days_observed,
        "supplier_lead_time_days": lead_time_days,
        "supplier_reliability_score": supplier_reliability,
        "data_reliability": data_reliability,
        "uncertainty_level": uncertainty_level,
        "reorder_point": reorder_point,
        "estimated_days_until_stockout": projected_runway_days,
        "projected_runway_days": projected_runway_days,
        "days_until_stockout_without_incoming": confirmed_stock_runway_days,
        "confirmed_stock_runway_days": confirmed_stock_runway_days,
        "expected_shortage_quantity": expected_shortage_quantity,
        "recommended_procurement_quantity": recommended_order_qty,
        "risk_category": risk_category,
        "contributing_factors": contributing_factors,
        "assumptions": [
            "Uses only Truth-Engine-verified, unexpired, non-quarantined inventory.",
            "Pads unlogged zero-demand calendar days within the observed lookback span and applies 70/30 recent-surge weighting on sustained upward shifts.",
            f"Safety stock buffer uses 95% service-level Z={Z_SCORE_95} over supplier lead time ({lead_time_days} days) plus {LEAD_TIME_ALERT_BUFFER_DAYS:.0f}-day procurement slack.",
        ],
        "limitations": [
            "Cannot anticipate unannounced post-prediction demand shocks or external epidemiological outbreaks.",
            "Risk categories are deterministic decision tiers, not calibrated probabilities.",
            "Predictions are decision-support estimates on synthetic data, not guaranteed clinical demand outcomes.",
        ],
    }


def list_stockout_predictions(
    db: Session,
    *,
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
    risk_category: Optional[str] = None,
    reference_now: Optional[datetime] = None,
) -> list[dict]:
    """Generate stockout predictions for active facility-medicine pairs with stock or consumption history."""
    pairs_from_inv = db.execute(
        select(InventoryRecord.facility_id, InventoryRecord.medicine_id).distinct()
    ).all()
    pairs_from_cons = db.execute(
        select(ConsumptionHistory.facility_id, ConsumptionHistory.medicine_id).distinct()
    ).all()
    pair_set = set(pairs_from_inv) | set(pairs_from_cons)

    if facility_id is not None:
        pair_set = {(fid, mid) for (fid, mid) in pair_set if fid == facility_id}
    if medicine_id is not None:
        pair_set = {(fid, mid) for (fid, mid) in pair_set if mid == medicine_id}

    facilities = {
        f.id: f
        for f in db.execute(select(HealthcareFacility).where(HealthcareFacility.is_active.is_(True))).scalars().all()
    }
    medicines = {m.id: m for m in db.execute(select(Medicine)).scalars().all()}
    now = _ensure_aware_utc(reference_now or datetime.now(timezone.utc))
    ctx = build_stockout_batch_context(
        db,
        reference_now=now,
        facility_id=facility_id,
        medicine_id=medicine_id,
    )

    results: list[dict] = []
    for fid, mid in sorted(pair_set):
        fac = facilities.get(fid)
        med = medicines.get(mid)
        if fac is None or med is None:
            continue
        pred = predict_facility_medicine_stockout(db, facility=fac, medicine=med, reference_now=now, context=ctx)
        if risk_category and pred["risk_category"] != risk_category:
            continue
        results.append(pred)

    risk_rank = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "INSUFFICIENT_DATA": 3, "LOW": 4}
    results.sort(
        key=lambda item: (
            risk_rank.get(item["risk_category"], 9),
            item["estimated_days_until_stockout"] if item["estimated_days_until_stockout"] is not None else 9999.0,
            item["facility_id"],
            item["medicine_id"],
        )
    )
    return results
