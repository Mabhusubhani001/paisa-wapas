"use client";

import { useEffect, useState } from "react";
import { ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import {
  auditUploadedDocument,
  checkBackendReady,
  clearAuditSession,
  formatPaiseINR,
  runSyntheticDemo,
  type AuditEnvelopeResponse,
  type DocType,
  type HealthReadyResponse,
} from "@/lib/api";
import { ConsentUploadPanel } from "@/components/ConsentUploadPanel";
import { FindingCard } from "@/components/FindingCard";

export function AuditWorkspace() {
  const [backendStatus, setBackendStatus] = useState<HealthReadyResponse | null>(null);
  const [envelope, setEnvelope] = useState<AuditEnvelopeResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    checkBackendReady().then((status) => {
      if (active) setBackendStatus(status);
    });
    return () => {
      active = false;
    };
  }, []);

  async function handleRunDemo() {
    setIsLoading(true);
    setErrorMessage(null);
    setSessionNotice(null);
    try {
      const result = await runSyntheticDemo("bank_statement_synthetic");
      setEnvelope(result);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to run sample demo.");
    } finally {
      setIsLoading(false);
    }
  }

  async function handleUploadFile(params: {
    file: File;
    docType: DocType;
    consentAcknowledged: boolean;
    redactPii: boolean;
  }) {
    setIsLoading(true);
    setErrorMessage(null);
    setSessionNotice(null);
    try {
      const result = await auditUploadedDocument(params);
      setEnvelope(result);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to audit upload.");
    } finally {
      setIsLoading(false);
    }
  }

  async function handleClearSession() {
    if (!envelope) return;
    const currentId = envelope.session.session_id;
    setIsLoading(true);
    setErrorMessage(null);
    try {
      await clearAuditSession(currentId);
      setEnvelope(null);
      setSessionNotice("Session data deleted from local storage.");
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not delete session.");
    } finally {
      setIsLoading(false);
    }
  }

  const session = envelope?.session;
  const summary = session?.summary_metrics;

  return (
    <div className="min-h-screen bg-[#F8FAFC]">
      <header className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-[#0F766E] text-sm font-bold text-white">
              ₹
            </span>
            <div>
              <span className="text-base font-semibold tracking-tight text-[#0F172A]">
                PaisaWapas
              </span>
              <span className="ml-2 hidden text-xs text-[#64748B] sm:inline">
                Zero-Login Financial Leakage Auditor
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {backendStatus ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1 text-xs text-[#475569]">
                <span
                  className={`h-2 w-2 rounded-full ${
                    backendStatus.database_ready ? "bg-[#0F766E]" : "bg-[#B91C1C]"
                  }`}
                  aria-hidden="true"
                />
                <span>{backendStatus.database_ready ? "API Ready" : "API Offline"}</span>
              </span>
            ) : null}

            {session ? (
              <button
                type="button"
                onClick={handleClearSession}
                disabled={isLoading}
                className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] transition-colors hover:border-[#B91C1C] hover:text-[#B91C1C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Clear Session</span>
              </button>
            ) : null}
          </div>
        </div>
      </header>

      <main id="main-content" className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6 sm:py-8">
        <div className="max-w-2xl">
          <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] sm:text-3xl">
            Spot recurring debits and verify every rupee with deterministic math
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-[#475569] sm:text-base">
            PaisaWapas separates document extraction from pure Python arithmetic—no
            LLM guesses rupee totals, and every observation stays linked to its exact
            statement row.
          </p>
        </div>

        <ConsentUploadPanel
          isLoading={isLoading}
          errorMessage={errorMessage}
          onRunDemo={handleRunDemo}
          onUploadFile={handleUploadFile}
        />

        {sessionNotice ? (
          <div
            role="status"
            aria-live="polite"
            className="rounded-lg border border-[#99F6E4] bg-[#F0FDFA] px-4 py-3 text-sm text-[#0F766E]"
          >
            {sessionNotice}
          </div>
        ) : null}

        {session && summary ? (
          <section aria-live="polite" className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-[#475569]">
              <div className="flex flex-wrap items-center gap-2">
                {session.redaction_check_status === "passed_automated_check" ? (
                  <span className="inline-flex items-center gap-1 font-medium text-[#0F766E]">
                    <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                    <span>{envelope?.redaction_note}</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 font-medium text-[#B45309]">
                    <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                    <span>{envelope?.redaction_note}</span>
                  </span>
                )}
              </div>
              <div className="flex items-center gap-3">
                <span>
                  Extraction:{" "}
                  <strong className="text-[#0F172A]">{session.extraction_status}</strong>
                </span>
                {session.is_synthetic_demo ? (
                  <span className="rounded bg-[#F1F5F9] px-2 py-0.5 font-medium text-[#334155]">
                    Synthetic Demo
                  </span>
                ) : null}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                <p className="text-xs font-medium text-[#64748B]">
                  Observed Recurring / Cycle
                </p>
                <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                  {formatPaiseINR(summary.recurring_cycle_total_paise)}
                </p>
                <p className="mt-1 text-xs text-[#64748B]">
                  Across {summary.finding_count} detected patterns
                </p>
              </div>

              <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                <p className="text-xs font-medium text-[#64748B]">
                  Annualised Estimate
                </p>
                <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                  {formatPaiseINR(summary.annualised_estimate_total_paise)}
                </p>
                <p className="mt-1 text-xs text-[#64748B]">
                  Assumes current cycle cadence continues
                </p>
              </div>

              <div className="rounded-xl border border-[#99F6E4] bg-[#F0FDFA] p-4">
                <p className="text-xs font-medium text-[#0F766E]">
                  Illustrative 10-Yr SIP*
                </p>
                <p className="mt-1 text-2xl font-semibold text-[#0F766E] tabular-nums">
                  {formatPaiseINR(summary.illustrative_sip_10yr_total_paise)}
                </p>
                <p className="mt-1 text-xs text-[#0F766E]">
                  *12.00% p.a. illustrative assumption; not guaranteed
                </p>
              </div>
            </div>

            {session.findings.length === 0 ? (
              <div className="rounded-xl border border-[#E2E8F0] bg-white p-6 text-center">
                <p className="text-sm font-medium text-[#0F172A]">
                  No recurring debit patterns detected in this extraction.
                </p>
                <p className="mt-1 text-xs text-[#64748B]">
                  {session.extraction_status === "failed"
                    ? "Document extraction failed—no numbers were guessed. Try a clearer PDF or image."
                    : "All parsed debits appeared to be one-off transactions."}
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {session.findings.map((finding) => (
                  <FindingCard key={finding.finding_id} finding={finding} />
                ))}
              </div>
            )}

            <footer className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-[#64748B]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  Rule bundle: <code className="font-mono">{session.rule_bundle_version}</code>{" "}
                  · Session expires automatically after 24h
                </span>
                {envelope?.telemetry.length ? (
                  <span>
                    Sarvam {envelope.telemetry[0].sarvam_product}:{" "}
                    {envelope.telemetry[0].latency_ms} ms (
                    {envelope.telemetry[0].usage_source})
                  </span>
                ) : (
                  <span>Local deterministic demo run (0 external API calls)</span>
                )}
              </div>
            </footer>
          </section>
        ) : null}
      </main>
    </div>
  );
}
