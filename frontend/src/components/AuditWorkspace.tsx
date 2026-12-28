"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  Mic,
  Receipt,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Volume2,
} from "lucide-react";
import {
  auditUploadedDocument,
  checkBackendReady,
  clearAuditSession,
  formatPaiseINR,
  generateSessionAudioBrief,
  runSyntheticDemo,
  type AudioBriefResponse,
  type AuditEnvelopeResponse,
  type ConfirmDraftResponse,
  type DemoPackId,
  type DocType,
  type HealthReadyResponse,
} from "@/lib/api";
import { ConsentUploadPanel } from "@/components/ConsentUploadPanel";
import { FindingCard } from "@/components/FindingCard";
import { PreSpendAssistant } from "@/components/PreSpendAssistant";
import { TelemetryDrawer } from "@/components/TelemetryDrawer";

export function AuditWorkspace() {
  const [activeTab, setActiveTab] = useState<"audit" | "pre_spend">("audit");
  const [backendStatus, setBackendStatus] = useState<HealthReadyResponse | null>(null);
  const [envelope, setEnvelope] = useState<AuditEnvelopeResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [includeAiDemo, setIncludeAiDemo] = useState(false);
  const [activeDemoPack, setActiveDemoPack] = useState<DemoPackId | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [telemetryOpen, setTelemetryOpen] = useState(false);
  const [briefLanguage, setBriefLanguage] = useState("enhi");
  const [briefLoading, setBriefLoading] = useState(false);
  const [audioBrief, setAudioBrief] = useState<AudioBriefResponse | null>(null);
  const handleCloseTelemetry = useCallback(() => setTelemetryOpen(false), []);

  useEffect(() => {
    let active = true;
    checkBackendReady().then((status) => {
      if (active) setBackendStatus(status);
    });
    return () => {
      active = false;
    };
  }, []);

  async function handleRunDemo(packId: DemoPackId) {
    setIsLoading(true);
    setActiveDemoPack(packId);
    setErrorMessage(null);
    setSessionNotice(null);
    setShowPreview(false);
    setAudioBrief(null);
    try {
      const result = await runSyntheticDemo(packId, includeAiDemo);
      setEnvelope(result);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to run sample demo.");
    } finally {
      setIsLoading(false);
      setActiveDemoPack(null);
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
    setShowPreview(false);
    setAudioBrief(null);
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
      setAudioBrief(null);
      setSessionNotice("Session data deleted from local storage.");
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not delete session.");
    } finally {
      setIsLoading(false);
    }
  }

  async function handleGenerateAudioBrief() {
    if (!envelope) return;
    setBriefLoading(true);
    setErrorMessage(null);
    try {
      const brief = await generateSessionAudioBrief(
        envelope.session.session_id,
        briefLanguage
      );
      setAudioBrief(brief);
      setEnvelope((prev) =>
        prev ? { ...prev, telemetry: [...prev.telemetry, ...brief.telemetry] } : prev
      );
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not generate family audio brief."
      );
    } finally {
      setBriefLoading(false);
    }
  }

  function handleDraftUpdated(res: ConfirmDraftResponse) {
    setEnvelope((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        session: {
          ...prev.session,
          findings: prev.session.findings.map((item) =>
            item.finding_id === res.finding.finding_id ? res.finding : item
          ),
        },
        telemetry: [...prev.telemetry, res.telemetry],
      };
    });
  }

  const session = envelope?.session;
  const summary = session?.summary_metrics;
  const billAndFeeTotalPaise = (session?.findings ?? [])
    .filter((f) => f.category === "bill_overcharge" || f.category === "fee_review")
    .reduce((acc, f) => acc + (f.deterministic_calc.one_time_observed_paise ?? 0), 0);
  const pharmaDiffTotalPaise = (session?.findings ?? [])
    .filter((f) => f.category === "pharma_comparison")
    .reduce((acc, f) => acc + (f.deterministic_calc.one_time_observed_paise ?? 0), 0);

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

            <button
              type="button"
              onClick={() => setTelemetryOpen(true)}
              className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] transition-colors hover:border-[#0F766E] hover:text-[#0F766E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
            >
              <Activity className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
              <span>Telemetry</span>
            </button>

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
        <div
          role="tablist"
          aria-label="PaisaWapas workspace modes"
          className="inline-flex w-full flex-wrap gap-2 rounded-xl border border-[#E2E8F0] bg-white p-1.5 sm:w-auto"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "audit"}
            onClick={() => setActiveTab("audit")}
            className={`inline-flex min-h-[44px] flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] sm:flex-none ${
              activeTab === "audit"
                ? "bg-[#0F766E] text-white"
                : "text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
            }`}
          >
            <Receipt className="h-4 w-4" aria-hidden="true" />
            <span>Statement &amp; Bill Auditor</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "pre_spend"}
            onClick={() => setActiveTab("pre_spend")}
            className={`inline-flex min-h-[44px] flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] sm:flex-none ${
              activeTab === "pre_spend"
                ? "bg-[#0F766E] text-white"
                : "text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
            }`}
          >
            <Mic className="h-4 w-4" aria-hidden="true" />
            <span>Pre-Spend Pause Assistant</span>
          </button>
        </div>

        {activeTab === "pre_spend" ? (
          <>
            <div className="max-w-2xl">
              <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] sm:text-3xl">
                Pause before you pay—hear your budget impact in your language
              </h1>
              <p className="mt-2 text-sm leading-relaxed text-[#475569] sm:text-base">
                Speak or type a planned expense to see exact remaining runway and 10-year
                opportunity cost with Sarvam Saaras, Prism, 105B, and Bulbul.
              </p>
            </div>
            <PreSpendAssistant />
          </>
        ) : (
          <>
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
              activeDemoPack={activeDemoPack}
              errorMessage={errorMessage}
              includeAiDemo={includeAiDemo}
              onToggleIncludeAiDemo={setIncludeAiDemo}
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
                  Type:{" "}
                  <strong className="text-[#0F172A]">
                    {session.doc_type.replaceAll("_", " ")}
                  </strong>
                </span>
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
              {billAndFeeTotalPaise > 0 ||
              (pharmaDiffTotalPaise === 0 &&
                (session.doc_type === "kirana_bill" ||
                  session.doc_type === "pharmacy_bill")) ? (
                <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                  <p className="text-xs font-medium text-[#64748B]">
                    Observed Bill Overcharge
                  </p>
                  <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                    {formatPaiseINR(billAndFeeTotalPaise)}
                  </p>
                  <p className="mt-1 text-xs text-[#64748B]">
                    MRP, line-math, duplicate, or fee discrepancies
                  </p>
                </div>
              ) : null}

              {pharmaDiffTotalPaise > 0 || session.doc_type === "pharmacy_bill" ? (
                <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                  <p className="text-xs font-medium text-[#64748B]">
                    Potential Unit-Price Diff
                  </p>
                  <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                    {formatPaiseINR(pharmaDiffTotalPaise)}
                  </p>
                  <p className="mt-1 text-xs text-[#64748B]">
                    Informational 6-attribute Jan Aushadhi comparison
                  </p>
                </div>
              ) : null}

              {summary.recurring_cycle_total_paise > 0 ||
              session.doc_type === "bank_statement" ||
              session.doc_type === "credit_card_bill" ? (
                <>
                  <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                    <p className="text-xs font-medium text-[#64748B]">
                      Observed Recurring / Cycle
                    </p>
                    <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                      {formatPaiseINR(summary.recurring_cycle_total_paise)}
                    </p>
                    <p className="mt-1 text-xs text-[#64748B]">
                      Across {summary.finding_count} surfaced items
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
                </>
              ) : null}
            </div>

            {session.findings.length === 0 ? (
              <div className="rounded-xl border border-[#E2E8F0] bg-white p-6 text-center">
                <p className="text-sm font-medium text-[#0F172A]">
                  {session.extraction_status === "failed"
                    ? "Extraction failed — no findings could be verified."
                    : session.doc_type === "bank_statement" ||
                        session.doc_type === "credit_card_bill"
                      ? "No recurring debit patterns or fee observations detected."
                      : "No arithmetic discrepancies, MRP overcharges, or duplicate items detected."}
                </p>
                <p className="mt-1 text-xs text-[#64748B]">
                  {session.extraction_status === "failed"
                    ? "No numbers were guessed. Try a clearer PDF or upright photo."
                    : session.doc_type === "pharmacy_bill"
                      ? "Printed arithmetic matched, and no eligible Jan Aushadhi generic matches were found."
                      : session.doc_type === "kirana_bill"
                        ? "Extracted line items and printed totals matched within rounding tolerance."
                        : "All parsed debits appeared to be one-off transactions."}
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="rounded-xl border border-[#E2E8F0] bg-white p-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0F172A]">
                        <Volume2 className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                        <span>Family Audio Brief (Sarvam 105B + Bulbul)</span>
                      </p>
                      <p className="mt-0.5 text-xs text-[#475569]">
                        Hear a plain-language summary of these exact audit figures in an Indian language.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label="Family audio brief language"
                        value={briefLanguage}
                        onChange={(e) => setBriefLanguage(e.target.value)}
                        className="min-h-[44px] rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                      >
                        <option value="enhi">Hinglish</option>
                        <option value="en-IN">English (India)</option>
                        <option value="hi-IN">Hindi</option>
                        <option value="te-IN">Telugu</option>
                        <option value="ta-IN">Tamil</option>
                        <option value="bn-IN">Bengali</option>
                        <option value="mr-IN">Marathi</option>
                        <option value="kn-IN">Kannada</option>
                        <option value="gu-IN">Gujarati</option>
                        <option value="pa-IN">Punjabi</option>
                      </select>
                      <button
                        type="button"
                        onClick={() => void handleGenerateAudioBrief()}
                        disabled={briefLoading}
                        className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg bg-[#0F766E] px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#0D625B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] disabled:opacity-60"
                      >
                        <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{briefLoading ? "Preparing Brief…" : "Listen to Brief"}</span>
                      </button>
                    </div>
                  </div>

                  {audioBrief ? (
                    <div className="mt-3 space-y-2 border-t border-[#E2E8F0] pt-3">
                      <p className="text-xs leading-relaxed text-[#0F172A]">
                        {audioBrief.brief_text}
                      </p>
                      {audioBrief.audio_base64 ? (
                        <audio
                          controls
                          src={`data:${audioBrief.audio_mime_type || "audio/mpeg"};base64,${audioBrief.audio_base64}`}
                          className="h-10 w-full"
                        />
                      ) : null}
                      <p className="text-[11px] text-[#64748B]">{audioBrief.disclaimer}</p>
                    </div>
                  ) : null}
                </div>

                {session.findings.map((finding) => (
                  <FindingCard
                    key={finding.finding_id}
                    sessionId={session.session_id}
                    finding={finding}
                    onDraftUpdated={handleDraftUpdated}
                  />
                ))}
              </div>
            )}

            {envelope?.extracted_preview?.length ? (
              <div className="rounded-xl border border-[#E2E8F0] bg-white px-4 py-3">
                <button
                  type="button"
                  onClick={() => setShowPreview((prev) => !prev)}
                  aria-expanded={showPreview}
                  className="inline-flex min-h-[44px] w-full cursor-pointer items-center justify-between gap-2 text-left text-sm font-medium text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                >
                  <span>
                    Extracted Rows Read ({envelope.extracted_preview.length})
                  </span>
                  {showPreview ? (
                    <ChevronUp className="h-4 w-4 text-[#475569]" aria-hidden="true" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-[#475569]" aria-hidden="true" />
                  )}
                </button>
                {showPreview ? (
                  <ul className="mt-2 space-y-1.5 border-t border-[#E2E8F0] pt-3">
                    {envelope.extracted_preview.map((line, idx) => (
                      <li
                        key={`preview-${idx}`}
                        className="rounded border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 font-mono text-xs text-[#334155] break-words"
                      >
                        {line}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}

            <footer className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-[#64748B]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  Rule bundle: <code className="font-mono">{session.rule_bundle_version}</code>{" "}
                  · Session expires automatically after 24h
                </span>
                {envelope?.telemetry.length ? (
                  <span className="tabular-nums">
                    {envelope.telemetry
                      .map(
                        (item) =>
                          `${item.sarvam_product}: ${item.latency_ms} ms (${item.status})`
                      )
                      .join(" · ")}
                  </span>
                ) : (
                  <span>Local deterministic demo run (0 external API calls)</span>
                )}
              </div>
            </footer>
          </section>
        ) : null}
          </>
        )}
      </main>
      <TelemetryDrawer open={telemetryOpen} onClose={handleCloseTelemetry} />
    </div>
  );
}
