"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Lock,
  Mic,
  PauseCircle,
  Sparkles,
  Square,
  Trash2,
  Volume2,
} from "lucide-react";
import {
  formatPaiseINR,
  parseRupeesInputToPaise,
  submitPreSpendPause,
  type PreSpendPrismAssessment,
  type PreSpendResponse,
} from "@/lib/api";

const MAX_RECORD_SECONDS = 25;

const LANGUAGE_OPTIONS = [
  { value: "enhi", label: "Hinglish (Hindi + English)" },
  { value: "en-IN", label: "English (India)" },
  { value: "hi-IN", label: "Hindi (हिन्दी)" },
  { value: "te-IN", label: "Telugu (తెలుగు)" },
  { value: "ta-IN", label: "Tamil (தமிழ்)" },
  { value: "bn-IN", label: "Bengali (বাংলা)" },
  { value: "mr-IN", label: "Marathi (मराठी)" },
  { value: "kn-IN", label: "Kannada (ಕನ್ನಡ)" },
  { value: "gu-IN", label: "Gujarati (ગુજરાતી)" },
  { value: "pa-IN", label: "Punjabi (ਪੰਜਾਬੀ)" },
  { value: "ml-IN", label: "Malayalam (മലയാളം)" },
  { value: "od-IN", label: "Odia (ଓଡ଼ିଆ)" },
];

const QUICK_PROMPTS = [
  "Should I buy ₹18,000 sneakers right now?",
  "Kya mujhe ₹3,500 monthly EMI par phone lena chahiye?",
  "Thinking of ordering ₹2,200 dinner & snacks tonight",
];

const RISK_META: Record<
  PreSpendPrismAssessment["risk_level"],
  { label: string; className: string }
> = {
  low_impact: {
    label: "Low Impact",
    className: "border-[#99F6E4] bg-[#F0FDFA] text-[#0F766E]",
  },
  consider_waiting: {
    label: "24h Pause Suggested",
    className: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]",
  },
  high_budget_strain: {
    label: "High Budget Strain",
    className: "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]",
  },
};

export function PreSpendAssistant() {
  const [budgetInput, setBudgetInput] = useState("24000");
  const [language, setLanguage] = useState("enhi");
  const [textInput, setTextInput] = useState("");
  const [isEmi, setIsEmi] = useState(false);
  const [consentAcknowledged, setConsentAcknowledged] = useState(false);

  const [isRecording, setIsRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [micNotice, setMicNotice] = useState<string | null>(null);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [result, setResult] = useState<PreSpendResponse | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (mediaStreamRef.current) {
        mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);

  function stopMediaResources() {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
    setIsRecording(false);
  }

  async function handleStartRecording() {
    setErrorMessage(null);
    setMicNotice(null);

    if (typeof window === "undefined" || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setMicNotice("Voice recording is unavailable in this browser. Describe your planned spend in the text box below instead.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      chunksRef.current = [];

      const preferredTypes = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
      const supportedType = preferredTypes.find((mime) => MediaRecorder.isTypeSupported(mime));
      const recorder = supportedType
        ? new MediaRecorder(stream, { mimeType: supportedType })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        const mime = recorder.mimeType || supportedType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: mime });
        if (blob.size > 0) {
          setRecordedBlob(blob);
        }
        stopMediaResources();
      };

      mediaRecorderRef.current = recorder;
      setRecordedBlob(null);
      setRecordSeconds(0);
      recorder.start();
      setIsRecording(true);

      timerRef.current = setInterval(() => {
        setRecordSeconds((prev) => {
          const next = prev + 1;
          if (next >= MAX_RECORD_SECONDS && mediaRecorderRef.current?.state === "recording") {
            mediaRecorderRef.current.stop();
          }
          return next;
        });
      }, 1000);
    } catch {
      stopMediaResources();
      setMicNotice("Microphone permission was denied or unavailable. Use the text box below seamlessly instead.");
    }
  }

  function handleStopRecording() {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === "recording") {
      mediaRecorderRef.current.stop();
    } else {
      stopMediaResources();
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);

    const budgetPaise = parseRupeesInputToPaise(budgetInput);
    if (budgetPaise === null) {
      setErrorMessage("Enter a valid remaining monthly budget in ₹ (for example, 24000).");
      return;
    }
    if (!consentAcknowledged) {
      setErrorMessage(
        "Confirm external Sarvam AI processing consent before checking your spend."
      );
      return;
    }
    if (!recordedBlob && !textInput.trim()) {
      setErrorMessage("Record a short voice note or type the purchase you are considering.");
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await submitPreSpendPause({
        audioBlob: recordedBlob,
        textInput: textInput.trim(),
        monthlyBudgetRemainingPaise: budgetPaise,
        language,
        consentAcknowledged,
        isRecurringEmi: isEmi ? true : null,
      });
      setResult(response);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not complete pre-spend check."
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  const impact = result?.deterministic_budget_impact;
  const prism = result?.prism_assessment;
  const consumedPctNum = impact?.pct_budget_consumed_bps
    ? Math.min(100, Math.round(impact.pct_budget_consumed_bps / 100))
    : 0;
  const audioSrc =
    result?.audio_base64
      ? `data:${result.audio_mime_type || "audio/mpeg"};base64,${result.audio_base64}`
      : null;

  return (
    <div className="space-y-6">
      <section
        aria-labelledby="prespend-heading"
        className="rounded-xl border border-[#E2E8F0] bg-white p-5 sm:p-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2
              id="prespend-heading"
              className="text-lg font-semibold tracking-tight text-[#0F172A]"
            >
              Voluntary Pre-Spend Pause Check
            </h2>
            <p className="mt-1 text-sm text-[#475569]">
              Speak or type what you&apos;re about to spend. PaisaWapas calculates exact
              budget runway and 10-year opportunity cost, then replies in your language.
            </p>
          </div>
          <span className="rounded-full border border-[#CBD5E1] bg-[#F8FAFC] px-2.5 py-1 text-[11px] font-medium text-[#475569]">
            Voluntary pause only · Never blocks UPI apps
          </span>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4" noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="remaining-budget-input"
                className="block text-sm font-medium text-[#0F172A]"
              >
                Remaining Monthly Discretionary Budget (₹)
              </label>
              <input
                id="remaining-budget-input"
                name="budget"
                type="text"
                inputMode="decimal"
                value={budgetInput}
                onChange={(e) => setBudgetInput(e.target.value)}
                placeholder="24000"
                className="mt-1.5 min-h-[44px] w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
              />
            </div>

            <div>
              <label
                htmlFor="voice-language-select"
                className="block text-sm font-medium text-[#0F172A]"
              >
                Language / Voice Reply
              </label>
              <select
                id="voice-language-select"
                name="language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="mt-1.5 min-h-[44px] w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
              >
                {LANGUAGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-[#0F172A]">
                1. Record Voice Note (max {MAX_RECORD_SECONDS}s)
              </span>
              {isRecording ? (
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#B91C1C] tabular-nums">
                  <span className="h-2 w-2 rounded-full bg-[#B91C1C]" aria-hidden="true" />
                  Recording {recordSeconds}s / {MAX_RECORD_SECONDS}s
                </span>
              ) : recordedBlob ? (
                <span className="text-xs font-medium text-[#0F766E]">
                  Voice clip ready ({Math.max(1, Math.round(recordedBlob.size / 1024))} KB)
                </span>
              ) : null}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!isRecording ? (
                <button
                  type="button"
                  onClick={handleStartRecording}
                  disabled={isSubmitting}
                  className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg bg-[#0F766E] px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#0D625B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] focus-visible:ring-offset-2 disabled:opacity-60"
                >
                  <Mic className="h-4 w-4" aria-hidden="true" />
                  <span>{recordedBlob ? "Record Again" : "Tap to Speak"}</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleStopRecording}
                  className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg bg-[#B91C1C] px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#991B1B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B91C1C] focus-visible:ring-offset-2"
                >
                  <Square className="h-4 w-4" aria-hidden="true" />
                  <span>Stop Recording</span>
                </button>
              )}

              {recordedBlob && !isRecording ? (
                <button
                  type="button"
                  onClick={() => setRecordedBlob(null)}
                  disabled={isSubmitting}
                  className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-xs font-medium text-[#334155] hover:border-[#B91C1C] hover:text-[#B91C1C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Remove Clip</span>
                </button>
              ) : null}
            </div>

            {micNotice ? (
              <p role="status" className="text-xs text-[#B45309]">
                {micNotice}
              </p>
            ) : null}

            <div className="border-t border-[#E2E8F0] pt-3">
              <label
                htmlFor="prespend-text-input"
                className="block text-sm font-medium text-[#0F172A]"
              >
                2. Or Type / Edit Your Planned Purchase
              </label>
              <textarea
                id="prespend-text-input"
                rows={2}
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder="e.g. Kya mujhe ₹18,000 ke sneakers abhi kharidne chahiye?"
                className="mt-1.5 w-full rounded-lg border border-[#CBD5E1] bg-white p-2.5 text-sm text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
              />
              <div className="mt-2 flex flex-wrap gap-1.5">
                {QUICK_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => {
                      setRecordedBlob(null);
                      setTextInput(sample);
                    }}
                    className="rounded-full border border-[#CBD5E1] bg-white px-2.5 py-1 text-xs text-[#334155] transition-colors hover:border-[#0F766E] hover:text-[#0F766E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="space-y-2 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
            <label className="flex min-h-[36px] cursor-pointer items-center gap-2.5 text-sm text-[#0F172A]">
              <input
                type="checkbox"
                checked={isEmi}
                onChange={(e) => setIsEmi(e.target.checked)}
                className="h-4 w-4 shrink-0 rounded border-[#94A3B8] text-[#0F766E] focus-visible:ring-[#0F766E]"
              />
              <span>Treat amount as a recurring monthly EMI / subscription</span>
            </label>

            <label className="flex min-h-[44px] cursor-pointer items-start gap-2.5 text-sm text-[#0F172A]">
              <input
                type="checkbox"
                checked={consentAcknowledged}
                onChange={(e) => {
                  setErrorMessage(null);
                  setConsentAcknowledged(e.target.checked);
                }}
                className="mt-1 h-4 w-4 shrink-0 rounded border-[#94A3B8] text-[#0F766E] focus-visible:ring-[#0F766E]"
              />
              <span>
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <Lock className="h-3.5 w-3.5 text-[#475569]" aria-hidden="true" />
                  External Processing Consent (Required)
                </span>
                <span className="mt-0.5 block text-xs text-[#475569]">
                  I understand my voice clip or text is processed ephemerally via Sarvam AI
                  (`Saaras`, `Prism`, `105B`, `Bulbul`) and never persisted.
                </span>
              </span>
            </label>
          </div>

          {errorMessage ? (
            <div
              role="alert"
              aria-live="polite"
              className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-sm text-[#991B1B]"
            >
              {errorMessage}
            </div>
          ) : null}

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isSubmitting || isRecording}
              className="inline-flex min-h-[44px] cursor-pointer items-center justify-center gap-2 rounded-lg bg-[#0F172A] px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#1E293B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <PauseCircle className="h-4 w-4" aria-hidden="true" />
              <span>{isSubmitting ? "Calculating & Thinking…" : "Pause & Check Impact"}</span>
            </button>
          </div>
        </form>
      </section>

      {result && impact ? (
        <section
          aria-live="polite"
          className="space-y-4 rounded-xl border border-[#E2E8F0] bg-white p-5 sm:p-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] pb-3">
            <div className="min-w-0">
              <p className="text-xs font-medium text-[#64748B]">
                Captured Query ({result.detected_language})
              </p>
              <p className="mt-0.5 text-sm font-medium text-[#0F172A] break-words">
                &ldquo;{result.transcript}&rdquo;
              </p>
            </div>
            {prism ? (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium tabular-nums ${RISK_META[prism.risk_level].className}`}
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  Prism: {RISK_META[prism.risk_level].label} (
                  {Math.round(prism.should_pause_prob * 100)}%)
                </span>
              </span>
            ) : null}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
              <p className="text-xs font-medium text-[#64748B]">Proposed Spend</p>
              <p className="mt-1 text-xl font-semibold text-[#0F172A] tabular-nums">
                {impact.proposed_spend_paise !== null
                  ? formatPaiseINR(impact.proposed_spend_paise)
                  : "Not detected"}
              </p>
              <p className="mt-0.5 text-xs text-[#64748B]">
                {impact.is_recurring_emi ? "Recurring monthly commitment" : "One-time purchase"}
              </p>
            </div>

            <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
              <p className="text-xs font-medium text-[#64748B]">Remaining After Spend</p>
              <p
                className={`mt-1 text-xl font-semibold tabular-nums ${
                  (impact.remaining_after_spend_paise ?? 0) < 0
                    ? "text-[#B91C1C]"
                    : "text-[#0F172A]"
                }`}
              >
                {impact.remaining_after_spend_paise !== null
                  ? formatPaiseINR(impact.remaining_after_spend_paise)
                  : "—"}
              </p>
              <p className="mt-0.5 text-xs text-[#64748B] tabular-nums">
                Consumes {impact.pct_budget_consumed_display ?? "—"} of budget
              </p>
            </div>

            <div className="rounded-lg border border-[#99F6E4] bg-[#F0FDFA] p-3.5">
              <p className="text-xs font-medium text-[#0F766E]">
                10-Yr Opportunity Cost*
              </p>
              <p className="mt-1 text-xl font-semibold text-[#0F766E] tabular-nums">
                {impact.illustrative_10yr_opportunity_cost_paise !== null
                  ? formatPaiseINR(impact.illustrative_10yr_opportunity_cost_paise)
                  : "—"}
              </p>
              <p className="mt-0.5 text-xs text-[#0F766E]">
                *12.00% p.a. illustrative; not guaranteed
              </p>
            </div>
          </div>

          {impact.pct_budget_consumed_bps !== null ? (
            <div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#E2E8F0]">
                <div
                  className={`h-full transition-all ${
                    consumedPctNum >= 75
                      ? "bg-[#B91C1C]"
                      : consumedPctNum >= 40
                        ? "bg-[#D97706]"
                        : "bg-[#0F766E]"
                  }`}
                  style={{ width: `${consumedPctNum}%` }}
                />
              </div>
              <p className="mt-1.5 text-xs text-[#475569]">
                Deterministic rule ({impact.rule_version}): {impact.deterministic_summary}
              </p>
            </div>
          ) : null}

          <div className="space-y-3 rounded-lg border border-[#E0E7FF] bg-[#F8FAFF] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#3730A3]">
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Vernacular Pause Reflection (Sarvam 105B + Bulbul)</span>
              </span>
              {prism ? (
                <span className="text-xs font-medium text-[#4338CA] capitalize">
                  Suggested window: {prism.recommended_pause_window.replaceAll("_", " ")}
                </span>
              ) : null}
            </div>

            <p className="text-sm leading-relaxed text-[#0F172A]">{result.guidance_text}</p>

            {audioSrc ? (
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Volume2 className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                <audio
                  ref={audioRef}
                  controls
                  src={audioSrc}
                  className="h-10 max-w-full flex-1"
                />
              </div>
            ) : (
              <p className="inline-flex items-center gap-1.5 text-xs text-[#B45309]">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Voice playback unavailable right now — showing text guidance above.</span>
              </p>
            )}
          </div>

          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <span>{result.disclaimer}</span>
            {result.telemetry.length > 0 ? (
              <span className="tabular-nums">
                {result.telemetry
                  .map((t) => `${t.sarvam_product}: ${t.latency_ms} ms (${t.status})`)
                  .join(" · ")}
              </span>
            ) : null}
          </footer>
        </section>
      ) : null}
    </div>
  );
}
