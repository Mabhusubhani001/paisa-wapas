export type VerificationStatus = "confirmed" | "probable" | "unverified" | "rejected";
export type ExtractionStatus = "validated" | "partial" | "failed";
export type RedactionCheckStatus =
  | "passed_automated_check"
  | "residual_pattern_detected"
  | "redaction_disabled";

export type DemoPackId =
  | "bank_statement_synthetic"
  | "pharmacy_bill_synthetic"
  | "kirana_bill_synthetic";

export type DocType =
  | "auto"
  | "bank_statement"
  | "credit_card_bill"
  | "pharmacy_bill"
  | "kirana_bill";

export interface Provenance {
  page_no: number | null;
  row_index: number | null;
  raw_text_redacted: string;
}

export interface DeterministicCalculation {
  rule_id: string;
  rule_version: string;
  inputs: Record<string, unknown>;
  one_time_observed_paise: number | null;
  recurring_cycle_paise: number | null;
  annualised_estimate_paise: number | null;
  illustrative_sip_10yr_paise: number | null;
  sip_assumption_note: string | null;
  explanation: string;
}

export interface PrismTriageResult {
  is_recoverable_prob: number;
  recommended_action:
    | "review_cancel_mandate"
    | "review_fee_inquiry"
    | "verify_bill_math"
    | "discuss_generic_option"
    | "keep_or_ignore";
  action_confidence: number;
  urgency_score: string;
  routing_score: number;
  routing_formula_version: string;
  routing_bucket:
    | "draft_ready_for_user_approval"
    | "needs_user_confirmation"
    | "low_priority_log";
}

export interface RecoveryGuidance {
  ai_generated: true;
  summary_text: string;
  user_action_steps: string[];
  draft_message: string | null;
  disclaimer: string;
}

export interface RegulatoryReference {
  source_key: string | null;
  verification_status: "verified" | "unresolved" | "not_applicable";
  summary: string | null;
  effective_date: string | null;
}

export interface AuditFinding {
  finding_id: string;
  category: "upi_autopay" | "fee_review" | "bill_overcharge" | "pharma_comparison";
  title: string;
  verification_status: VerificationStatus;
  observed_evidence: Provenance[];
  extraction_status: ExtractionStatus;
  deterministic_calc: DeterministicCalculation;
  prism_triage: PrismTriageResult | null;
  guidance_draft: RecoveryGuidance | null;
  regulatory_basis: RegulatoryReference;
  assumptions_and_limitations: string[];
}

export interface AuditSummaryMetrics {
  one_time_observed_total_paise: number;
  recurring_cycle_total_paise: number;
  annualised_estimate_total_paise: number;
  illustrative_sip_10yr_total_paise: number;
  finding_count: number;
}

export interface AuditSessionResponse {
  session_id: string;
  doc_type: string;
  is_synthetic_demo: boolean;
  redaction_check_status: RedactionCheckStatus;
  rule_bundle_version: string;
  extraction_status: ExtractionStatus;
  summary_metrics: AuditSummaryMetrics;
  findings: AuditFinding[];
  created_at: string;
  expires_at: string;
}

export interface AdapterUsageRecord {
  sarvam_product: "doc_ai" | "prism" | "105b" | "saaras" | "bulbul";
  model_name: string;
  latency_ms: number;
  usage_source: "provider_reported" | "local_estimate";
  provider_usage: Record<string, unknown> | null;
  input_units: number | null;
  output_units: number | null;
  estimated_cost_paise: number | null;
  pricing_table_version: string;
  status: "ok" | "timeout" | "error" | "fallback";
  error_code: string | null;
}

export interface AuditEnvelopeResponse {
  session: AuditSessionResponse;
  telemetry: AdapterUsageRecord[];
  redaction_note: string;
  extracted_preview: string[];
}

export interface ConfirmDraftResponse {
  finding: AuditFinding;
  telemetry: AdapterUsageRecord;
}

export interface PreSpendBudgetImpact {
  rule_version: string;
  monthly_budget_remaining_paise: number;
  proposed_spend_paise: number | null;
  spend_source: "explicit_override" | "transcript_parsed" | "not_detected";
  remaining_after_spend_paise: number | null;
  pct_budget_consumed_bps: number | null;
  pct_budget_consumed_display: string | null;
  is_recurring_emi: boolean;
  illustrative_10yr_opportunity_cost_paise: number | null;
  opportunity_cost_assumption_note: string | null;
  deterministic_summary: string;
}

export interface PreSpendPrismAssessment {
  should_pause_prob: number;
  risk_level: "low_impact" | "consider_waiting" | "high_budget_strain";
  risk_confidence: number;
  recommended_pause_window: string;
}

export interface PreSpendResponse {
  transcript: string;
  detected_language: string;
  proposed_spend_paise: number | null;
  deterministic_budget_impact: PreSpendBudgetImpact;
  prism_assessment: PreSpendPrismAssessment | null;
  guidance_text: string;
  audio_base64: string | null;
  audio_mime_type: string | null;
  fallback_used: boolean;
  disclaimer: string;
  telemetry: AdapterUsageRecord[];
  latency_ms: number;
}

export interface AudioBriefResponse {
  session_id: string;
  language: string;
  brief_text: string;
  audio_base64: string | null;
  audio_mime_type: string | null;
  fallback_used: boolean;
  disclaimer: string;
  telemetry: AdapterUsageRecord[];
}

export interface TelemetryLogEntry {
  id: number;
  session_id: string | null;
  sarvam_product: "doc_ai" | "prism" | "105b" | "saaras" | "bulbul";
  model_name: string;
  latency_ms: number;
  usage_source: "provider_reported" | "local_estimate";
  input_units: number | null;
  output_units: number | null;
  estimated_cost_paise: number | null;
  status: "ok" | "timeout" | "error" | "fallback";
  error_code: string | null;
  created_at: string;
}

export interface ProductTelemetryAggregate {
  calls: number;
  ok_calls: number;
  avg_latency_ms: number;
  estimated_cost_paise: number;
}

export interface TelemetrySummaryResponse {
  total_calls: number;
  total_estimated_cost_paise: number;
  by_product: Record<string, ProductTelemetryAggregate>;
  recent_logs: TelemetryLogEntry[];
}

export interface HealthReadyResponse {
  status: "ready" | "not_ready";
  database_ready: boolean;
  sarvam_api_key_configured: boolean;
  rule_bundle_version: string;
}

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, "") ||
  "http://localhost:8000";

const inrWholeFormatter = new Intl.NumberFormat("en-IN");

/** Format integer paise into Indian Rupees without floating-point arithmetic. */
export function formatPaiseINR(amountPaise: number): string {
  const safePaise = Math.trunc(amountPaise);
  const sign = safePaise < 0 ? "-" : "";
  const abs = Math.abs(safePaise);
  const rupees = Math.floor(abs / 100);
  const paise = abs % 100;
  return `${sign}₹${inrWholeFormatter.format(rupees)}.${String(paise).padStart(2, "0")}`;
}

async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const data = (await res.json()) as { message?: string };
    if (data.message) return data.message;
  } catch {
    // ignore JSON parse failure
  }
  return `Request failed (${res.status}). Check that the backend API is running.`;
}

export async function checkBackendReady(): Promise<HealthReadyResponse | null> {
  try {
    const res = await fetch(`${API_BASE}/health/ready`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as HealthReadyResponse;
  } catch {
    return null;
  }
}

export async function runSyntheticDemo(
  packId: DemoPackId = "bank_statement_synthetic",
  includeAi = false
): Promise<AuditEnvelopeResponse> {
  const query = includeAi ? "?include_ai=true" : "";
  const res = await fetch(
    `${API_BASE}/api/audit/demo/${encodeURIComponent(packId)}${query}`,
    {
      method: "POST",
    }
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as AuditEnvelopeResponse;
}

export async function confirmFindingDraft(
  sessionId: string,
  findingId: string,
  language = "en-IN"
): Promise<ConfirmDraftResponse> {
  const res = await fetch(
    `${API_BASE}/api/sessions/${encodeURIComponent(sessionId)}/findings/${encodeURIComponent(findingId)}/confirm-draft`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ language }),
    }
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as ConfirmDraftResponse;
}

export async function auditUploadedDocument(params: {
  file: File;
  docType: DocType;
  consentAcknowledged: boolean;
  redactPii: boolean;
}): Promise<AuditEnvelopeResponse> {
  const formData = new FormData();
  formData.append("file", params.file);
  formData.append("doc_type", params.docType);
  formData.append("consent_acknowledged", String(params.consentAcknowledged));
  formData.append("redact_pii", String(params.redactPii));
  formData.append("language", "en-IN");

  const res = await fetch(`${API_BASE}/api/audit/document`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as AuditEnvelopeResponse;
}

/** Parse INR string into integer paise using string math (no floating-point drift). */
export function parseRupeesInputToPaise(raw: string): number | null {
  const cleaned = raw.replace(/[₹,\s]/g, "").trim();
  if (!cleaned || !/^\d+(?:\.\d{1,2})?$/.test(cleaned)) {
    return null;
  }
  const [wholePart, fracPart = ""] = cleaned.split(".");
  const rupees = Number.parseInt(wholePart, 10);
  const paise = Number.parseInt(fracPart.padEnd(2, "0"), 10);
  if (!Number.isSafeInteger(rupees) || !Number.isSafeInteger(paise)) {
    return null;
  }
  return rupees * 100 + paise;
}

export async function clearAuditSession(sessionId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 404) {
    throw new Error(await parseErrorMessage(res));
  }
}

export async function submitPreSpendPause(params: {
  audioBlob?: Blob | null;
  textInput: string;
  monthlyBudgetRemainingPaise: number;
  language: string;
  consentAcknowledged: boolean;
  isRecurringEmi?: boolean | null;
}): Promise<PreSpendResponse> {
  const formData = new FormData();
  formData.append("consent_acknowledged", String(params.consentAcknowledged));
  formData.append(
    "monthly_budget_remaining_paise",
    String(Math.trunc(params.monthlyBudgetRemainingPaise))
  );
  formData.append("text_input", params.textInput);
  formData.append("language", params.language);
  if (params.isRecurringEmi !== null && params.isRecurringEmi !== undefined) {
    formData.append("is_recurring_emi", String(params.isRecurringEmi));
  }
  if (params.audioBlob) {
    const ext = params.audioBlob.type.includes("mp4") ? "mp4" : "webm";
    formData.append("audio", params.audioBlob, `pause_clip.${ext}`);
  }

  const res = await fetch(`${API_BASE}/api/voice/pre-spend-pause`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as PreSpendResponse;
}

export async function generateSessionAudioBrief(
  sessionId: string,
  language = "enhi"
): Promise<AudioBriefResponse> {
  const res = await fetch(
    `${API_BASE}/api/sessions/${encodeURIComponent(sessionId)}/audio-brief`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ language }),
    }
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as AudioBriefResponse;
}

export async function fetchRecentTelemetry(limit = 30): Promise<TelemetrySummaryResponse> {
  const res = await fetch(`${API_BASE}/api/telemetry?limit=${limit}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as TelemetrySummaryResponse;
}
