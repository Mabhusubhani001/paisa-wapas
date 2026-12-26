"use client";

import { useRef, useState } from "react";
import { FileUp, Landmark, Lock, Pill, Receipt, ShieldCheck } from "lucide-react";
import type { DemoPackId, DocType } from "@/lib/api";

interface ConsentUploadPanelProps {
  isLoading: boolean;
  activeDemoPack: DemoPackId | null;
  errorMessage: string | null;
  includeAiDemo: boolean;
  onToggleIncludeAiDemo: (next: boolean) => void;
  onRunDemo: (packId: DemoPackId) => Promise<void>;
  onUploadFile: (params: {
    file: File;
    docType: DocType;
    consentAcknowledged: boolean;
    redactPii: boolean;
  }) => Promise<void>;
}

const DEMO_PACKS: { id: DemoPackId; label: string; Icon: typeof Landmark }[] = [
  { id: "bank_statement_synthetic", label: "Bank Statement", Icon: Landmark },
  { id: "pharmacy_bill_synthetic", label: "Pharmacy Bill", Icon: Pill },
  { id: "kirana_bill_synthetic", label: "Kirana Bill", Icon: Receipt },
];

export function ConsentUploadPanel({
  isLoading,
  activeDemoPack,
  errorMessage,
  includeAiDemo,
  onToggleIncludeAiDemo,
  onRunDemo,
  onUploadFile,
}: ConsentUploadPanelProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [docType, setDocType] = useState<DocType>("auto");
  const [consentAcknowledged, setConsentAcknowledged] = useState(false);
  const [redactPii, setRedactPii] = useState(true);
  const [localError, setLocalError] = useState<string | null>(null);

  const combinedError = localError || errorMessage;

  async function handleUploadSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLocalError(null);

    if (!selectedFile) {
      setLocalError("Choose a PDF, PNG, JPEG, or WEBP file before auditing.");
      return;
    }
    if (!consentAcknowledged) {
      setLocalError(
        "Confirm external Sarvam AI processing consent before uploading your file."
      );
      return;
    }

    await onUploadFile({
      file: selectedFile,
      docType,
      consentAcknowledged,
      redactPii,
    });
  }

  return (
    <section
      aria-labelledby="audit-input-heading"
      className="rounded-xl border border-[#E2E8F0] bg-white p-5 sm:p-6"
    >
      <div className="space-y-3">
        <div className="min-w-0">
          <h2
            id="audit-input-heading"
            className="text-lg font-semibold tracking-tight text-[#0F172A]"
          >
            Check a Statement or Bill
          </h2>
          <p className="mt-1 text-sm text-[#475569]">
            Try any synthetic Indian sample in one tap, or upload your own redacted
            file (max 10&nbsp;MB, up to 10&nbsp;pages).
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {DEMO_PACKS.map(({ id, label, Icon }) => {
            const runningThis = isLoading && activeDemoPack === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => onRunDemo(id)}
                disabled={isLoading}
                className="inline-flex min-h-[44px] cursor-pointer items-center justify-center gap-2 rounded-lg bg-[#0F766E] px-3.5 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#0D625B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                <span>{runningThis ? "Running…" : `Try ${label}`}</span>
              </button>
            );
          })}
        </div>

        <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2.5 text-xs text-[#475569]">
          <input
            type="checkbox"
            name="includeAiDemo"
            checked={includeAiDemo}
            onChange={(e) => onToggleIncludeAiDemo(e.target.checked)}
            disabled={isLoading}
            className="h-4 w-4 shrink-0 rounded border-[#94A3B8] text-[#0F766E] focus-visible:ring-[#0F766E]"
          />
          <span>
            Include live <strong className="font-medium text-[#0F172A]">Sarvam Prism</strong> triage &amp;{" "}
            <strong className="font-medium text-[#0F172A]">105B</strong> guidance on sample runs
            (uploaded documents run AI triage automatically)
          </span>
        </label>
      </div>

      <hr className="my-5 border-[#E2E8F0]" />

      <form onSubmit={handleUploadSubmit} className="space-y-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="doc-type-select"
              className="block text-sm font-medium text-[#0F172A]"
            >
              Document Type (Auto-detected)
            </label>
            <select
              id="doc-type-select"
              name="docType"
              value={docType}
              onChange={(e) => setDocType(e.target.value as DocType)}
              className="mt-1.5 min-h-[44px] w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
            >
              <option value="auto">Auto-detect (Recommended)</option>
              <option value="bank_statement">Bank / UPI Statement</option>
              <option value="credit_card_bill">Credit Card Bill</option>
              <option value="pharmacy_bill">Pharmacy Bill</option>
              <option value="kirana_bill">Kirana / Grocery Bill</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="statement-file-input"
              className="block text-sm font-medium text-[#0F172A]"
            >
              Statement or Bill File
            </label>
            <div className="mt-1.5 flex items-center gap-2">
              <input
                ref={fileInputRef}
                id="statement-file-input"
                name="file"
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp"
                onChange={(e) => {
                  setLocalError(null);
                  setSelectedFile(e.target.files?.[0] ?? null);
                }}
                className="sr-only"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex min-h-[44px] w-full cursor-pointer items-center justify-between gap-2 rounded-lg border border-dashed border-[#94A3B8] bg-[#F8FAFC] px-3 py-2 text-left text-sm text-[#0F172A] transition-colors hover:border-[#0F766E] hover:bg-[#F0FDFA] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
              >
                <span className="truncate">
                  {selectedFile ? selectedFile.name : "Choose PDF, PNG, JPEG, or WEBP…"}
                </span>
                <FileUp className="h-4 w-4 shrink-0 text-[#475569]" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        <div className="space-y-2.5 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
          <label className="flex min-h-[44px] cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              name="redactPii"
              checked={redactPii}
              onChange={(e) => setRedactPii(e.target.checked)}
              className="mt-1 h-4 w-4 shrink-0 rounded border-[#94A3B8] text-[#0F766E] focus-visible:ring-[#0F766E]"
            />
            <span className="text-sm text-[#0F172A]">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <ShieldCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                Redact personal identifiers on a derivative copy
              </span>
              <span className="mt-0.5 block text-xs text-[#475569]">
                Masks PAN, phone numbers, account numbers, IFSC, emails, and image
                EXIF metadata before external transmission. Reduces—but cannot
                guarantee 100% removal of—identifying text.
              </span>
            </span>
          </label>

          <label className="flex min-h-[44px] cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              name="consentAcknowledged"
              checked={consentAcknowledged}
              onChange={(e) => {
                setLocalError(null);
                setConsentAcknowledged(e.target.checked);
              }}
              className="mt-1 h-4 w-4 shrink-0 rounded border-[#94A3B8] text-[#0F766E] focus-visible:ring-[#0F766E]"
            />
            <span className="text-sm text-[#0F172A]">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <Lock className="h-4 w-4 text-[#475569]" aria-hidden="true" />
                External Processing Consent (Required for Uploads)
              </span>
              <span className="mt-0.5 block text-xs text-[#475569]">
                I understand a derivative copy of this file is sent to Sarvam AI APIs
                for extraction. Raw uploads are processed ephemerally and never
                persisted.
              </span>
            </span>
          </label>
        </div>

        {combinedError ? (
          <div
            role="alert"
            aria-live="polite"
            className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-sm text-[#991B1B]"
          >
            {combinedError}
          </div>
        ) : null}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={isLoading}
            className="inline-flex min-h-[44px] cursor-pointer items-center justify-center gap-2 rounded-lg border border-[#0F172A] bg-[#0F172A] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#1E293B] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <FileUp className="h-4 w-4" aria-hidden="true" />
            <span>{isLoading ? "Auditing…" : "Audit Uploaded File"}</span>
          </button>
        </div>
      </form>
    </section>
  );
}
