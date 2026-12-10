export type UserRole = 'ADMIN' | 'FACILITY_STAFF' | 'COURIER';

export interface UserProfile {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  facility_id: number | null;
  facility_name: string | null;
  courier_profile_id: number | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: UserProfile;
}

export interface Facility {
  id: number;
  facility_code: string;
  name: string;
  facility_type: string;
  district: string;
  region_zone: string;
  address_summary: string;
  latitude: number;
  longitude: number;
  cold_chain_capable: boolean;
  storage_capacity_units: number;
  is_synthetic_demo: boolean;
  is_active: boolean;
}

export interface Medicine {
  id: number;
  medicine_code: string;
  name: string;
  generic_name: string;
  category: string;
  dosage_form: string;
  unit: string;
  storage_requirement: string;
  unit_cost_inr: number;
  is_essential: boolean;
  min_shelf_life_days_for_transfer: number;
}

export interface InventoryRecord {
  id: number;
  facility_id: number;
  facility_code: string;
  facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  storage_requirement: string;
  batch_id: number;
  batch_number: string;
  manufacturing_date: string;
  expiry_date: string;
  batch_is_valid: boolean;
  quantity_on_hand: number;
  reserved_quantity: number;
  quarantined_quantity: number;
  confirmed_transferable_quantity: number;
  safety_stock_level: number;
  last_verified_at: string;
  verification_status: 'VERIFIED' | 'STALE' | 'QUARANTINED' | 'INVALID';
  is_transferable_confirmed: boolean;
  verification_notes: string | null;
}

export interface InventoryTransaction {
  id: number;
  transaction_ref: string;
  inventory_record_id: number;
  facility_id: number;
  medicine_id: number;
  batch_id: number;
  transaction_type: string;
  quantity_delta: number;
  previous_quantity: number;
  new_quantity: number;
  has_supporting_document: boolean;
  reference_note: string | null;
  created_at: string;
  truth_engine_warnings: string[];
}

export interface ConsumptionPoint {
  id: number;
  facility_id: number;
  medicine_id: number;
  usage_date: string;
  quantity_consumed: number;
  is_synthetic_demo: boolean;
}

export interface ValidationIssue {
  id: number;
  facility_id: number;
  facility_code: string;
  facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  batch_id: number | null;
  batch_number: string | null;
  inventory_record_id: number | null;
  transaction_ref: string | null;
  issue_type: string;
  severity: string;
  explanation: string;
  recommended_action: string;
  status: string;
  blocks_transfer: boolean;
  resolution_note: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface TruthScanSummary {
  records_scanned: number;
  batches_scanned: number;
  new_issues_created: number;
  total_open_issues: number;
  issues_by_type: Record<string, number>;
}

export interface IncomingOrderDisclosure {
  order_code: string;
  order_type: 'PURCHASE_ORDER' | 'TRANSFER' | string;
  status: string;
  ordered_quantity: number;
  received_quantity: number;
  remaining_expected_quantity: number;
  expected_arrival_date: string | null;
  reliability_tag: 'EXPECTED' | 'AT_RISK' | 'DISRUPTED' | string;
  note: string;
}

export interface ProcurementScenario {
  scenario_key: string;
  label: string;
  expected_supply_units: number;
  projected_runway_days: number | null;
  note: string;
}

export interface StockoutPrediction {
  facility_id: number;
  facility_code: string;
  facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  unit: string;
  storage_requirement: string;
  total_reported_quantity: number;
  confirmed_available_quantity: number;
  excluded_unverified_quantity: number;
  incoming_stock_quantity: number;
  expected_incoming_quantity?: number;
  expected_arrival_date?: string | null;
  projected_stock_position?: number;
  incoming_within_lead_time: number;
  incoming_supply_status?: 'NONE' | 'EXPECTED' | 'AT_RISK' | 'DISRUPTED' | string;
  incoming_order_disclosures?: IncomingOrderDisclosure[];
  procurement_scenarios?: ProcurementScenario[];
  configured_safety_stock: number;
  effective_safety_stock: number;
  avg_daily_consumption: number;
  demand_std_dev: number;
  demand_cv: number;
  days_observed: number;
  supplier_lead_time_days: number;
  supplier_reliability_score?: number;
  data_reliability?: string;
  uncertainty_level?: string;
  reorder_point: number;
  estimated_days_until_stockout: number | null;
  projected_runway_days?: number | null;
  days_until_stockout_without_incoming: number | null;
  confirmed_stock_runway_days?: number | null;
  expected_shortage_quantity: number | null;
  recommended_procurement_quantity: number;
  risk_category: 'CRITICAL' | 'HIGH' | 'MODERATE' | 'INSUFFICIENT_DATA' | 'LOW';
  contributing_factors: string[];
  assumptions: string[];
  limitations: string[];
}

export interface ExpiryRiskReport {
  inventory_record_id: number;
  facility_id: number;
  facility_code: string;
  facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  unit: string;
  storage_requirement: string;
  batch_id: number;
  batch_number: string;
  expiry_date: string;
  days_to_expiry: number;
  is_expired: boolean;
  quantity_on_hand: number;
  confirmed_available_quantity: number;
  verification_status: string;
  avg_daily_consumption: number;
  expected_consumption_before_expiry: number;
  projected_unused_units_at_expiry: number;
  estimated_wastage_value_inr: number;
  expiry_risk_level: 'EXPIRED' | 'CRITICAL' | 'HIGH' | 'MODERATE' | 'LOW';
  fefo_priority_rank: number | null;
  transfer_feasible: boolean;
  transfer_recommendations: Array<{
    target_facility_id: number;
    target_facility_code: string;
    target_facility_name: string;
    recommended_quantity: number;
    target_daily_consumption: number;
    target_consumable_before_expiry: number;
    distance_km: number;
    estimated_travel_minutes: number;
  }>;
  transfer_rejection_reasons: string[];
  recommended_action: string;
}

export interface RedistributionPlan {
  receiving_facility_id: number;
  receiving_facility_code: string;
  receiving_facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  unit: string | null;
  storage_requirement: string;
  receiving_risk_category: string;
  receiving_confirmed_stock: number | null;
  target_quantity: number;
  transfer_feasible: boolean;
  blocking_reason: string | null;
  recommended_sources: Array<{
    source_facility_id: number;
    source_facility_code: string;
    source_facility_name: string;
    recommended_batch_id: number;
    recommended_batch_number: string;
    batch_expiry_date: string;
    days_to_expiry: number;
    recommended_quantity: number;
    source_confirmed_available_before: number;
    source_protected_reserve: number;
    source_remaining_after_transfer: number;
    excluded_unverified_units: number;
    risk_to_supplier: string;
    distance_km: number;
    estimated_travel_minutes: number;
    estimated_transport_cost_inr: number;
    feasibility_score: number;
    reason_for_recommendation: string;
  }>;
  rejected_sources: Array<{
    source_facility_id: number;
    source_facility_code: string;
    source_facility_name: string;
    confirmed_available: number;
    excluded_unverified_units: number;
    rejection_reason: string;
  }>;
}

export interface CounterfactualScenarioItem {
  strategy: 'DO_NOTHING' | 'REDISTRIBUTE' | 'PROCURE' | 'HYBRID';
  label: string;
  feasible: boolean;
  expected_shortage_days: number;
  quantity_available_over_horizon: number;
  expected_delivery_time_hours: number | null;
  estimated_procurement_cost_inr: number;
  estimated_transport_cost_inr: number;
  estimated_total_cost_inr: number;
  expiry_wastage_risk: string;
  risk_to_supplying_facility: string;
  recommended_source_facility_id?: number;
  recommended_quantity?: number;
  bridge_transfer_quantity?: number;
  procurement_quantity?: number;
  summary: string;
}

export interface CounterfactualResponse {
  facility_id: number;
  facility_code: string;
  facility_name: string;
  medicine_id: number;
  medicine_code: string;
  medicine_name: string;
  unit: string;
  evaluation_horizon_days: number;
  current_confirmed_stock: number;
  avg_daily_consumption: number;
  current_risk_category: string;
  recommended_strategy: string;
  scenarios: CounterfactualScenarioItem[];
  assumptions: string[];
  disclaimer: string;
}

export interface NetworkSimulationResponse {
  id: number;
  scenario_code: string;
  name: string;
  scenario_type: string;
  parameters: Record<string, unknown>;
  created_at: string;
  baseline_summary: {
    risk_counts: Record<string, number>;
    critical_or_high_count: number;
    total_projected_shortage_units: number;
  };
  simulated_no_intervention_summary: {
    risk_counts: Record<string, number>;
    critical_or_high_count: number;
    total_projected_shortage_units: number;
  };
  simulated_with_intervention_summary: {
    risk_counts: Record<string, number>;
    critical_or_high_count: number;
    total_projected_shortage_units: number;
  };
  shortages_mitigated_count: number;
  affected_facilities_count: number;
  affected_pairs: Array<{
    facility_id: number;
    facility_code: string;
    facility_name: string;
    medicine_id: number;
    medicine_code: string;
    medicine_name: string;
    baseline_risk: string;
    simulated_risk: string;
    baseline_days_until_stockout: number | null;
    simulated_days_until_stockout: number | null;
    simulated_shortage_quantity: number | null;
  }>;
  proposed_interventions: Array<{
    action: string;
    source_facility_id: number;
    source_facility_code: string;
    source_facility_name: string;
    destination_facility_id: number;
    destination_facility_code: string;
    destination_facility_name: string;
    medicine_id: number;
    medicine_name: string;
    quantity: number;
    distance_km: number;
    estimated_travel_minutes: number;
  }>;
  assumptions: string[];
}

export interface TransferRequestItem {
  id: number;
  request_code: string;
  source_facility_id: number;
  source_facility_name: string;
  destination_facility_id: number;
  destination_facility_name: string;
  medicine_id: number;
  medicine_name: string;
  batch_id: number | null;
  quantity_requested: number;
  urgency: string;
  status: string;
  feasibility_score: number | null;
  estimated_distance_km: number | null;
  estimated_travel_minutes: number | null;
  rationale: string | null;
  rejection_reason: string | null;
  delivery_job_id: number | null;
  delivery_job_status: string | null;
  created_at: string;
}

export interface CourierJob {
  id: number;
  job_code: string;
  transfer_request_id: number;
  status: string;
  requires_cold_chain: boolean;
  requires_controlled_handling: boolean;
  storage_requirement: string;
  medicine_name: string;
  package_units: number;
  unit: string;
  estimated_distance_km: number;
  estimated_travel_minutes: number;
  pickup_zone: string;
  destination_zone: string;
  pickup_distance_from_courier_km: number;
  reassignment_count: number;
  pickup_facility_name: string | null;
  pickup_address: string | null;
  pickup_latitude: number | null;
  pickup_longitude: number | null;
  destination_facility_name: string | null;
  destination_address: string | null;
  destination_latitude: number | null;
  destination_longitude: number | null;
  accepted_at: string | null;
  picked_up_at: string | null;
  delivered_at: string | null;
  created_at: string;
  events: Array<{
    id: number;
    event_type: string;
    notes: string | null;
    created_at: string;
  }>;
}

export interface DispatchMonitoringResponse {
  couriers: Array<{
    id: number;
    courier_code: string;
    full_name: string;
    vehicle_type: string;
    max_capacity_units: number;
    cold_chain_certified: boolean;
    controlled_substance_certified: boolean;
    is_available: boolean;
    simulated_zone: string;
    simulated_latitude: number;
    simulated_longitude: number;
  }>;
  jobs: Array<{
    id: number;
    job_code: string;
    transfer_request_id: number;
    status: string;
    medicine_name: string;
    package_units: number;
    requires_cold_chain: boolean;
    source_facility_name: string;
    destination_facility_name: string;
    assigned_courier_code: string | null;
    assigned_courier_name: string | null;
    estimated_distance_km: number;
    estimated_travel_minutes: number;
    reassignment_count: number;
    failure_reason: string | null;
    events: Array<{
      id: number;
      event_type: string;
      notes: string | null;
      created_at: string;
    }>;
  }>;
}

export interface AuditLogItem {
  id: number;
  actor_user_id: number | null;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  facility_id: number | null;
  outcome: string;
  details_json: string;
  ip_address: string | null;
  created_at: string;
}
