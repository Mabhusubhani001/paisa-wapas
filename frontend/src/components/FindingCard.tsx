"use client";

import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  HelpCircle,
  XCircle,
} from "lucide-react";
import { formatPaiseINR, type AuditFinding, type VerificationStatus } from "@/lib/api";

interface FindingCardProps {
  finding: AuditFinding;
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

export function FindingCard({ finding }: FindingCardProps) {
  const [expanded, setExpanded] = useState(false);
  const statusInfo = STATUS_META[finding.verification_status];
  const StatusIcon = statusInfo.Icon;
  const calc = finding.deterministic_calc;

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
