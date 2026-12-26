"use client";

import { useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  HelpCircle,
  Sparkles,
  XCircle,
} from "lucide-react";
import {
  confirmFindingDraft,
  formatPaiseINR,
  type AuditFinding,
  type ConfirmDraftResponse,
  type PrismTriageResult,
  type VerificationStatus,
} from "@/lib/api";

interface FindingCardProps {
  sessionId: string;
  finding: AuditFinding;
  onDraftUpdated?: (res: ConfirmDraftResponse) => void;
}

const STATUS_META: Record<
  VerificationStatus,
  { label: string; className: string; Icon: typeof CheckCircle2 }
> = {
  confirmed: {
    label: "Confirmed",
    className: "border-[#99F6E4] bg-[#F0FDFA] text-[#0F766E]",
    Icon: CheckCircle2,
  },
  probable: {
    label: "Probable Pattern",
    className: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]",
    Icon: AlertCircle,
  },
  unverified: {
    label: "Unverified",
    className: "border-[#CBD5E1] bg-[#F1F5F9] text-[#334155]",
    Icon: HelpCircle,
  },
  rejected: {
    label: "Rejected",
    className: "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]",
    Icon: XCircle,
  },
};

const ROUTING_META: Record<
  PrismTriageResult["routing_bucket"],
  { label: string; className: string }
> = {
  draft_ready_for_user_approval: {
    label: "Prism: Draft Ready",
    className: "border-[#C7D2FE] bg-[#EEF2FF] text-[#3730A3]",
  },
  needs_user_confirmation: {
    label: "Prism: Needs Confirmation",
    className: "border-[#E2E8F0] bg-[#F8FAFC] text-[#334155]",
  },
  low_priority_log: {
    label: "Prism: Low Priority",
    className: "border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B]",
  },
};

const ACTION_LABELS: Record<PrismTriageResult["recommended_action"], string> = {
  review_cancel_mandate: "Review or revoke recurring mandate",
  review_fee_inquiry: "Request bank / issuer fee clarification",
  verify_bill_math: "Verify bill calculation at counter",
  discuss_generic_option: "Ask doctor / pharmacist about generic option",
  keep_or_ignore: "Likely routine — keep or ignore",
};

export function FindingCard({ sessionId, finding, onDraftUpdated }: FindingCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [isDrafting, setIsDrafting] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [editedDraft, setEditedDraft] = useState(
    () => finding.guidance_draft?.draft_message ?? ""
  );
  const [copied, setCopied] = useState(false);

  const statusInfo = STATUS_META[finding.verification_status];
  const StatusIcon = statusInfo.Icon;
  const calc = finding.deterministic_calc;
  const prism = finding.prism_triage;
  const guidance = finding.guidance_draft;
  const routingInfo = prism ? ROUTING_META[prism.routing_bucket] : null;

  async function handleConfirmDraft() {
    setIsDrafting(true);
    setDraftError(null);
    try {
      const res = await confirmFindingDraft(sessionId, finding.finding_id);
      setEditedDraft(res.finding.guidance_draft?.draft_message ?? "");
      onDraftUpdated?.(res);
    } catch (err) {
      setDraftError(
        err instanceof Error ? err.message : "Could not generate guidance draft."
      );
    } finally {
      setIsDrafting(false);
    }
  }

  async function handleCopyDraft() {
    if (!editedDraft.trim()) return;
    try {
      await navigator.clipboard.writeText(editedDraft);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setDraftError("Clipboard copy failed. You can copy the text directly above.");
    }
  }

  return (
    <article className="rounded-xl border border-[#E2E8F0] bg-white p-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusInfo.className}`}
            >
              <StatusIcon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{statusInfo.label}</span>
            </span>
            {prism && routingInfo ? (
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium tabular-nums ${routingInfo.className}`}
              >
                <Sparkles className="h-3 w-3" aria-hidden="true" />
                <span>
                  {routingInfo.label} ({Math.round(prism.routing_score * 100)}%)
                </span>
              </span>
            ) : null}
            <span className="text-xs text-[#64748B]">
              Deterministic rule ({calc.rule_version})
            </span>
          </div>
          <h3 className="mt-2 text-base font-semibold text-[#0F172A] break-words">
            {finding.title}
          </h3>
          <p className="mt-1 text-sm leading-relaxed text-[#475569]">
            {calc.explanation}
          </p>
        </div>
      </div>

      {finding.category === "upi_autopay" ? (
        <dl className="mt-4 grid grid-cols-1 gap-3 border-t border-[#E2E8F0] pt-4 sm:grid-cols-3">
          <div>
            <dt className="text-xs font-medium text-[#64748B]">Observed per Cycle</dt>
            <dd className="mt-0.5 text-base font-semibold text-[#0F172A] tabular-nums">
              {calc.recurring_cycle_paise !== null
                ? formatPaiseINR(calc.recurring_cycle_paise)
                : "—"}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-[#64748B]">Annualised Estimate</dt>
            <dd className="mt-0.5 text-base font-semibold text-[#0F172A] tabular-nums">
              {calc.annualised_estimate_paise !== null
                ? formatPaiseINR(calc.annualised_estimate_paise)
                : "—"}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-[#64748B]">
              10-Yr SIP* (Illustrative)
            </dt>
            <dd className="mt-0.5 text-base font-semibold text-[#0F766E] tabular-nums">
              {calc.illustrative_sip_10yr_paise !== null
                ? formatPaiseINR(calc.illustrative_sip_10yr_paise)
                : "—"}
            </dd>
          </div>
        </dl>
      ) : (
        <dl className="mt-4 grid grid-cols-1 gap-3 border-t border-[#E2E8F0] pt-4 sm:grid-cols-2">
          <div>
            <dt className="text-xs font-medium text-[#64748B]">
              {finding.category === "pharma_comparison"
                ? "Potential Unit-Price Comparison"
                : finding.category === "fee_review"
                  ? "Observed Fee Charge"
                  : "Observed One-Time Discrepancy"}
            </dt>
            <dd className="mt-0.5 text-base font-semibold text-[#0F172A] tabular-nums">
              {calc.one_time_observed_paise !== null
                ? formatPaiseINR(calc.one_time_observed_paise)
                : "Withheld (incomplete label)"}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-[#64748B]">Evidence Scope</dt>
            <dd className="mt-0.5 text-sm font-medium text-[#475569]">
              {finding.observed_evidence.length} extracted line(s)
            </dd>
          </div>
        </dl>
      )}

      {finding.category === "pharma_comparison" ? (
        <p className="mt-3 rounded-lg border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-xs leading-relaxed text-[#92400E]">
          Informational price comparison only — never alter, substitute, or stop
          prescribed medication on your own. Always consult your prescribing doctor
          or a licensed pharmacist.
        </p>
      ) : null}

      {prism || guidance ? (
        <section
          aria-label="AI-generated triage and reviewable draft"
          className="mt-4 space-y-3 rounded-lg border border-[#E0E7FF] bg-[#F8FAFF] p-3.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#3730A3]">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              <span>AI Interpretation &amp; Human-Reviewed Draft</span>
            </span>
            <span className="text-[11px] font-medium text-[#4338CA]">
              Generated by Sarvam AI — never alters deterministic rupees
            </span>
          </div>

          {prism ? (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#334155]">
              <span>
                Actionable likelihood:{" "}
                <strong className="font-semibold text-[#0F172A] tabular-nums">
                  {Math.round(prism.is_recoverable_prob * 100)}%
                </strong>
              </span>
              <span>
                Suggested step:{" "}
                <strong className="font-semibold text-[#0F172A]">
                  {ACTION_LABELS[prism.recommended_action]}
                </strong>{" "}
                <span className="tabular-nums text-[#64748B]">
                  ({Math.round(prism.action_confidence * 100)}%)
                </span>
              </span>
              <span>
                Urgency:{" "}
                <strong className="font-semibold capitalize text-[#0F172A]">
                  {prism.urgency_score.replaceAll("_", " ")}
                </strong>
              </span>
            </div>
          ) : null}

          {guidance ? (
            <div className="space-y-2.5 border-t border-[#E0E7FF] pt-2.5">
              <p className="text-xs leading-relaxed text-[#1E293B]">
                {guidance.summary_text}
              </p>

              {guidance.user_action_steps.length > 0 ? (
                <ol className="list-decimal space-y-1 pl-4 text-xs text-[#334155]">
                  {guidance.user_action_steps.map((step, idx) => (
                    <li key={`${finding.finding_id}-step-${idx}`}>{step}</li>
                  ))}
                </ol>
              ) : null}

              {guidance.draft_message !== null ? (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label
                      htmlFor={`draft-${finding.finding_id}`}
                      className="text-xs font-medium text-[#0F172A]"
                    >
                      Editable message draft (review before you copy or send):
                    </label>
                    <button
                      type="button"
                      onClick={handleCopyDraft}
                      className="inline-flex min-h-[36px] cursor-pointer items-center gap-1.5 rounded-md border border-[#CBD5E1] bg-white px-2.5 py-1 text-xs font-medium text-[#0F172A] transition-colors hover:border-[#0F766E] hover:text-[#0F766E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                    >
                      {copied ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Copy Draft</span>
                        </>
                      )}
                    </button>
                  </div>
                  <textarea
                    id={`draft-${finding.finding_id}`}
                    rows={4}
                    value={editedDraft}
                    onChange={(e) => setEditedDraft(e.target.value)}
                    className="w-full rounded-lg border border-[#CBD5E1] bg-white p-2.5 text-xs leading-relaxed text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                  />
                </div>
              ) : null}

              <p className="text-[11px] leading-relaxed text-[#475569]">
                {guidance.disclaimer}
              </p>
            </div>
          ) : prism && prism.routing_bucket !== "low_priority_log" ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E0E7FF] pt-2.5">
              <p className="text-xs text-[#334155]">
                Waiting for your confirmation before generating an editable draft.
              </p>
              <button
                type="button"
                onClick={handleConfirmDraft}
                disabled={isDrafting}
                className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg bg-[#3730A3] px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#312E81] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#3730A3] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isDrafting ? "Generating Draft…" : "Confirm & Draft Message"}</span>
              </button>
            </div>
          ) : null}

          {draftError ? (
            <p
              role="alert"
              className="rounded border border-[#FECACA] bg-[#FEF2F2] px-2.5 py-1.5 text-xs text-[#991B1B]"
            >
              {draftError}
            </p>
          ) : null}
        </section>
      ) : null}

      <div className="mt-4">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-sm font-medium text-[#0F766E] transition-colors hover:bg-[#F0FDFA] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
        >
          <span>{expanded ? "Hide Evidence & Assumptions" : "Show Evidence & Assumptions"}</span>
          {expanded ? (
            <ChevronUp className="h-4 w-4" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-4 w-4" aria-hidden="true" />
          )}
        </button>

        {expanded ? (
          <div className="mt-3 space-y-4 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-sm">
            <div>
              <h4 className="font-medium text-[#0F172A]">
                Document Provenance ({finding.observed_evidence.length} rows)
              </h4>
              <ul className="mt-2 space-y-1.5">
                {finding.observed_evidence.map((ev, idx) => (
                  <li
                    key={`${finding.finding_id}-ev-${idx}`}
                    className="rounded border border-[#E2E8F0] bg-white px-3 py-2 font-mono text-xs text-[#334155] break-words"
                  >
                    <span className="font-semibold text-[#0F172A]">
                      Page {ev.page_no ?? "?"}, Row {ev.row_index ?? "?"}:
                    </span>{" "}
                    {ev.raw_text_redacted}
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <h4 className="font-medium text-[#0F172A]">Regulatory Basis</h4>
              <p className="mt-1 text-xs text-[#475569]">
                {finding.regulatory_basis.summary ??
                  "No statutory claim applied."}
              </p>
            </div>

            <div>
              <h4 className="font-medium text-[#0F172A]">
                Assumptions & Limitations
              </h4>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-[#475569]">
                {finding.assumptions_and_limitations.map((note, idx) => (
                  <li key={`${finding.finding_id}-note-${idx}`}>{note}</li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
      </div>
    </article>
  );
}
