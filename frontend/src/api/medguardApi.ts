import { apiRequest } from './client';
import type {
  AuditLogItem,
  ConsumptionPoint,
  CounterfactualResponse,
  CourierJob,
  DispatchMonitoringResponse,
  ExpiryRiskReport,
  Facility,
  InventoryRecord,
  InventoryTransaction,
  Medicine,
  NetworkSimulationResponse,
  RedistributionPlan,
  StockoutPrediction,
  TokenResponse,
  TransferRequestItem,
  TruthScanSummary,
  UserProfile,
  ValidationIssue,
} from '../types/api';

export const medguardApi = {
  login: (email: string, password: string) =>
    apiRequest<TokenResponse>(
      '/api/v1/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) },
      { skipAuthRedirect: true },
    ),

  me: () => apiRequest<UserProfile>('/api/v1/auth/me'),

  logout: () =>
    apiRequest<{ status: string }>(
      '/api/v1/auth/logout',
      { method: 'POST' },
      { skipAuthRedirect: true },
    ),

  listFacilities: () => apiRequest<Facility[]>('/api/v1/facilities'),
  listMedicines: () => apiRequest<Medicine[]>('/api/v1/medicines'),

  listInventory: (facilityId?: number, medicineId?: number) => {
    const params = new URLSearchParams();
    if (facilityId) params.set('facility_id', String(facilityId));
    if (medicineId) params.set('medicine_id', String(medicineId));
    const q = params.toString();
    return apiRequest<InventoryRecord[]>(`/api/v1/inventory${q ? `?${q}` : ''}`);
  },

  listTransactions: (facilityId?: number) => {
    const params = new URLSearchParams();
    if (facilityId) params.set('facility_id', String(facilityId));
    const q = params.toString();
    return apiRequest<InventoryTransaction[]>(`/api/v1/inventory/transactions${q ? `?${q}` : ''}`);
  },

  listConsumptionHistory: (facilityId?: number, medicineId?: number) => {
    const params = new URLSearchParams();
    if (facilityId) params.set('facility_id', String(facilityId));
    if (medicineId) params.set('medicine_id', String(medicineId));
    const q = params.toString();
    return apiRequest<ConsumptionPoint[]>(`/api/v1/inventory/consumption-history${q ? `?${q}` : ''}`);
  },

  createTransaction: (payload: {
    transaction_ref: string;
    facility_id: number;
    medicine_id: number;
    batch_id: number;
    transaction_type: 'RECEIPT' | 'CONSUMPTION' | 'ADJUSTMENT';
    quantity_delta: number;
    has_supporting_document: boolean;
    reference_note?: string;
  }) =>
    apiRequest<InventoryTransaction>('/api/v1/inventory/transactions', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  verifyInventoryRecord: (recordId: number, physical_counted_quantity: number, notes?: string) =>
    apiRequest<InventoryRecord>(`/api/v1/inventory/${recordId}/verify`, {
      method: 'POST',
      body: JSON.stringify({ physical_counted_quantity, notes }),
    }),

  listValidationIssues: (facilityId?: number, status?: string) => {
    const params = new URLSearchParams();
    if (facilityId) params.set('facility_id', String(facilityId));
    if (status) params.set('status', status);
    const q = params.toString();
    return apiRequest<ValidationIssue[]>(`/api/v1/truth-engine/issues${q ? `?${q}` : ''}`);
  },

  runTruthScan: (facilityId?: number) =>
    apiRequest<TruthScanSummary>('/api/v1/truth-engine/scan', {
      method: 'POST',
      body: JSON.stringify(facilityId ? { facility_id: facilityId } : {}),
    }),

  resolveIssue: (
    issueId: number,
    payload: {
      resolution_status: 'RESOLVED' | 'ACKNOWLEDGED' | 'REJECTED';
      resolution_note: string;
      corrected_quantity?: number;
    },
  ) =>
    apiRequest<ValidationIssue>(`/api/v1/truth-engine/issues/${issueId}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listStockoutPredictions: (facilityId?: number, riskCategory?: string) => {
    const params = new URLSearchParams();
    if (facilityId) params.set('facility_id', String(facilityId));
    if (riskCategory) params.set('risk_category', riskCategory);
    const q = params.toString();
    return apiRequest<StockoutPrediction[]>(`/api/v1/intelligence/stockout-predictions${q ? `?${q}` : ''}`);
  },

  listExpiryRisks: (facilityId?: number, horizonDays = 90) => {
    const params = new URLSearchParams({ horizon_days: String(horizonDays) });
    if (facilityId) params.set('facility_id', String(facilityId));
    return apiRequest<ExpiryRiskReport[]>(`/api/v1/intelligence/expiry-risks?${params.toString()}`);
  },

  getRedistributionPlan: (receivingFacilityId: number, medicineId: number, requestedQuantity?: number) => {
    const params = new URLSearchParams({
      receiving_facility_id: String(receivingFacilityId),
      medicine_id: String(medicineId),
    });
    if (requestedQuantity) params.set('requested_quantity', String(requestedQuantity));
    return apiRequest<RedistributionPlan>(`/api/v1/intelligence/redistribution-options?${params.toString()}`);
  },

  runCounterfactual: (facility_id: number, medicine_id: number, target_quantity?: number) =>
    apiRequest<CounterfactualResponse>('/api/v1/intelligence/counterfactual-decisions', {
      method: 'POST',
      body: JSON.stringify({ facility_id, medicine_id, target_quantity }),
    }),

  runNetworkSimulation: (payload: {
    name: string;
    scenario_type:
      | 'DEMAND_SPIKE'
      | 'SUPPLIER_DELAY'
      | 'WAREHOUSE_DISRUPTION'
      | 'MEDICINE_UNAVAILABLE'
      | 'MULTI_FACILITY_SHORTAGE';
    demand_multiplier: number;
    supplier_delay_days: number;
    disrupted_facility_id?: number;
    target_facility_ids?: number[];
    target_medicine_id?: number;
    apply_interventions: boolean;
  }) =>
    apiRequest<NetworkSimulationResponse>('/api/v1/simulations/network', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listNetworkSimulations: () => apiRequest<NetworkSimulationResponse[]>('/api/v1/simulations/network'),

  listTransfers: (status?: string) => {
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    const q = params.toString();
    return apiRequest<TransferRequestItem[]>(`/api/v1/transfers${q ? `?${q}` : ''}`);
  },

  createTransfer: (payload: {
    source_facility_id: number;
    destination_facility_id: number;
    medicine_id: number;
    quantity_requested: number;
    urgency: 'CRITICAL' | 'HIGH' | 'MODERATE';
  }) =>
    apiRequest<TransferRequestItem>('/api/v1/transfers', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  reviewTransfer: (transferId: number, decision: 'APPROVED' | 'REJECTED', decision_notes?: string) =>
    apiRequest<TransferRequestItem>(`/api/v1/transfers/${transferId}/review`, {
      method: 'POST',
      body: JSON.stringify({ decision, decision_notes }),
    }),

  getHandoverOtp: (transferId: number) =>
    apiRequest<{ transfer_request_id: number; delivery_job_id: number; job_code: string; handover_otp: string; status: string }>(
      `/api/v1/transfers/${transferId}/handover-otp`,
    ),

  confirmTransferHandover: (transferId: number, otp_code: string) =>
    apiRequest<{ job_id: number; status: string; quantity_settled: number }>(
      `/api/v1/transfers/${transferId}/confirm-handover`,
      { method: 'POST', body: JSON.stringify({ otp_code }) },
    ),

  listCourierOffers: () => apiRequest<CourierJob[]>('/api/v1/deliveries/offers'),
  listMyCourierJobs: () => apiRequest<CourierJob[]>('/api/v1/deliveries/my-jobs'),
  getDispatchMonitoring: () => apiRequest<DispatchMonitoringResponse>('/api/v1/deliveries/monitoring'),

  acceptOffer: (jobId: number) =>
    apiRequest<CourierJob>(`/api/v1/deliveries/${jobId}/accept`, { method: 'POST' }),
  rejectOffer: (jobId: number, notes?: string) =>
    apiRequest<{ job_id: number; status: string }>(`/api/v1/deliveries/${jobId}/reject`, {
      method: 'POST',
      body: JSON.stringify({ notes }),
    }),
  pickupDelivery: (jobId: number, notes?: string) =>
    apiRequest<CourierJob>(`/api/v1/deliveries/${jobId}/pickup`, {
      method: 'POST',
      body: JSON.stringify({ notes }),
    }),
  inTransitDelivery: (jobId: number, notes?: string) =>
    apiRequest<CourierJob>(`/api/v1/deliveries/${jobId}/in-transit`, {
      method: 'POST',
      body: JSON.stringify({ notes }),
    }),
  confirmDeliveryOtp: (jobId: number, otp_code: string) =>
    apiRequest<{ job_id: number; status: string; quantity_settled: number }>(
      `/api/v1/deliveries/${jobId}/confirm-delivery`,
      { method: 'POST', body: JSON.stringify({ otp_code }) },
    ),
  cancelDelivery: (jobId: number, reason: string) =>
    apiRequest<{ job_id: number; status: string }>(`/api/v1/deliveries/${jobId}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  failDelivery: (jobId: number, reason: string) =>
    apiRequest<{ job_id: number; status: string }>(`/api/v1/deliveries/${jobId}/fail`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  reassignDelivery: (jobId: number, notes?: string) =>
    apiRequest<{ job_id: number; status: string; reassignment_count: number }>(
      `/api/v1/deliveries/${jobId}/reassign`,
      { method: 'POST', body: JSON.stringify({ notes }) },
    ),

  listAuditLogs: (limit = 100) => apiRequest<AuditLogItem[]>(`/api/v1/audit-logs?limit=${limit}`),
};
