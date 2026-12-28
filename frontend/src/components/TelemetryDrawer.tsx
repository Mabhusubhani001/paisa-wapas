"use client";

import { useEffect, useState } from "react";
import { Activity, RefreshCw, X } from "lucide-react";
import {
  fetchRecentTelemetry,
  formatPaiseINR,
  type TelemetrySummaryResponse,
} from "@/lib/api";

interface TelemetryDrawerProps {
  open: boolean;
  onClose: () => void;
}

const PRODUCT_LABELS: Record<string, string> = {
  doc_ai: "Document AI",
  prism: "Sarvam Prism",
  "105b": "Sarvam 105B",
  saaras: "Saaras STT",
  bulbul: "Bulbul TTS",
};

export function TelemetryDrawer({ open, onClose }: TelemetryDrawerProps) {
  const [data, setData] = useState<TelemetrySummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadTelemetry() {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchRecentTelemetry(30);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load telemetry.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    let active = true;
    fetchRecentTelemetry(30)
      .then((res) => {
        if (active) {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Could not load telemetry.");
        }
      });

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      active = false;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#0F172A]/40"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-labelledby="telemetry-drawer-title"
        className="flex h-full w-full max-w-xl flex-col bg-white shadow-xl"
      >
        <div className="flex items-center justify-between border-b border-[#E2E8F0] px-5 py-4">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
            <h2
              id="telemetry-drawer-title"
              className="text-base font-semibold text-[#0F172A]"
            >
              Sarvam AI Telemetry &amp; Usage Drawer
            </h2>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void loadTelemetry()}
              disabled={loading}
              className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:border-[#0F766E] hover:text-[#0F766E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close telemetry drawer"
              className="inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center rounded-lg border border-[#CBD5E1] bg-white text-[#475569] hover:text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F766E]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          <p className="text-xs leading-relaxed text-[#475569]">
            Live PII-free audit log across all 5 Sarvam adapters. Cost estimates only apply
            where deterministic unit pricing is configured (<code className="font-mono">2026-12-v1</code>).
          </p>

          {error ? (
            <div
              role="alert"
              className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]"
            >
              {error}
            </div>
          ) : null}

          {data ? (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                  <p className="text-xs text-[#64748B]">Recorded AI Calls</p>
                  <p className="mt-0.5 text-xl font-semibold text-[#0F172A] tabular-nums">
                    {data.total_calls}
                  </p>
                </div>
                <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                  <p className="text-xs text-[#64748B]">Known Estimated Cost</p>
                  <p className="mt-0.5 text-xl font-semibold text-[#0F172A] tabular-nums">
                    {formatPaiseINR(data.total_estimated_cost_paise)}
                  </p>
                </div>
              </div>

              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[#64748B]">
                  By Sarvam Product
                </h3>
                {Object.keys(data.by_product).length === 0 ? (
                  <p className="mt-2 text-xs text-[#64748B]">
                    No external AI calls recorded yet. Upload a document, enable AI on a sample, or run Pre-Spend Pause.
                  </p>
                ) : (
                  <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {Object.entries(data.by_product).map(([product, agg]) => (
                      <div
                        key={product}
                        className="rounded-lg border border-[#E2E8F0] bg-white p-3 text-xs"
                      >
                        <div className="flex items-center justify-between font-semibold text-[#0F172A]">
                          <span>{PRODUCT_LABELS[product] ?? product}</span>
                          <span className="tabular-nums">
                            {agg.ok_calls}/{agg.calls} ok
                          </span>
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[#475569] tabular-nums">
                          <span>Avg {agg.avg_latency_ms} ms</span>
                          <span>Est. {formatPaiseINR(agg.estimated_cost_paise)}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[#64748B]">
                  Recent Calls (Newest First)
                </h3>
                <div className="mt-2 space-y-2">
                  {data.recent_logs.map((item) => (
                    <div
                      key={item.id}
                      className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-[#0F172A]">
                          {PRODUCT_LABELS[item.sarvam_product] ?? item.sarvam_product}{" "}
                          <span className="font-normal text-[#64748B]">
                            ({item.model_name})
                          </span>
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                            item.status === "ok"
                              ? "bg-[#F0FDFA] text-[#0F766E]"
                              : "bg-[#FEF2F2] text-[#B91C1C]"
                          }`}
                        >
                          {item.status}
                          {item.error_code ? ` · ${item.error_code}` : ""}
                        </span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[#475569] tabular-nums">
                        <span>Latency: {item.latency_ms} ms</span>
                        <span>Usage: {item.usage_source}</span>
                        <span>
                          Units: {item.input_units ?? "—"} in / {item.output_units ?? "—"} out
                        </span>
                        <span>
                          Est:{" "}
                          {item.estimated_cost_paise !== null
                            ? formatPaiseINR(item.estimated_cost_paise)
                            : "—"}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : loading ? (
            <p className="text-xs text-[#64748B]">Loading telemetry…</p>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
