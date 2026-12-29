# PaisaWapas

**Vernacular Financial Leakage Auditor & Voluntary Pre-Spend Pause Assistant for Indian Households**  
*Built for the Sarvam AI Year-End Hackathon — Resolution 03: Save More Money*

**Live App:** https://paisa-wapas-iota.vercel.app/

PaisaWapas helps Indian households audit bank/card statements, pharmacy bills, and kirana receipts using deterministic Python arithmetic (`Zero LLM Math`) backed by **5 isolated Sarvam AI adapters**, plus a **voice/text Pre-Spend Pause Assistant** that calculates remaining monthly budget runway and illustrative 10-year opportunity cost in 11+ Indian languages and Hinglish before a user chooses to spend.

---

## How Judges Can Test in 2 Minutes

1. **Open Live App & Confirm Readiness:** Visit https://paisa-wapas-iota.vercel.app/ and verify the top-right header pill reads **`API Ready`** *(zero login required; if the free-tier backend is waking up from sleep, allow ~30s and refresh once)*.
2. **Test Statement & Bill Auditing (`Statement & Bill Auditor` tab):**
   - **One-Tap Synthetic Demos:** Optionally tick **`Include live Sarvam Prism triage & 105B guidance on sample runs`**, then click **`Try Bank Statement`**, **`Try Pharmacy Bill`**, or **`Try Kirana Bill`**.
   - **Or Upload Any Real Bill/Statement:** Leave **`Document Type`** on **`Auto-detect (Recommended)`**, choose a PDF/photo, keep derivative PII redaction enabled, tick **`External Processing Consent`**, and click **`Audit Uploaded File`**.
   - **Verify Auditability & HITL:** Expand **`Show Evidence & Assumptions`** to check exact `Page / Row` provenance, click **`Confirm & Draft Message`** on a `Prism: Needs Confirmation` card to generate an editable **`Sarvam 105B`** counter/bank draft, and click **`Listen to Brief`** in **`Family Audio Brief`** for **`Bulbul`** vernacular playback.
3. **Test Voice & Text Pre-Spend Reflection (`Pre-Spend Pause Assistant` tab):**
   - Enter remaining monthly discretionary budget (`₹`), pick a language (`Hinglish`, `Hindi`, `Telugu`, `Tamil`, `English`, etc.), tick **`External Processing Consent`**, and either click **`Tap to Speak`** (up to `25s`, e.g., *"Kya mujhe 10,000 EMI par phone lena chahiye?"*) or click any sample prompt chip.
   - Click **`Pause & Check Impact`** to inspect **`Saaras`** transcription, pure-Python budget runway & illustrative 10-year opportunity cost (`pre_spend_v1.0`), **`Sarvam Prism`** risk triage, **`Sarvam 105B`** reflection, and **`Bulbul`** audio playback.
4. **Inspect Telemetry & Privacy Controls:**
   - Click **`Telemetry`** in the header to view live `ok` statuses, latencies, and `provider_reported` vs `local_estimate` usage across all 5 Sarvam adapters (`GET /api/telemetry`).
   - Click **`Clear Session`** to immediately delete persisted session records (`DELETE /api/sessions/{session_id}`).

---

## Product Boundaries & Honesty Commitments

- **Zero External Payment Interception:** A web app/PWA cannot hook into or block UPI/banking apps (`GPay`, `PhonePe`, `Paytm`). PaisaWapas's Pre-Spend Pause Assistant is strictly a **voluntary reflection tool**.
- **Zero LLM Math:** All rupee arithmetic, rounding (`ROUND_HALF_UP`), recurrence detection, GST/line checks, strict 6-attribute medicine matching, and compounding run deterministically in pure Python (`int` paise and `decimal.Decimal` — `float` is rejected by `TypeError`).
- **Human-in-the-Loop Action Only:** Findings never auto-send emails or revoke mandates. Users review calibrated probabilities from `Sarvam Prism` and explicitly confirm before `Sarvam 105B` generates an editable draft.
- **Informational Medicine Comparisons Only:** Jan Aushadhi generic comparisons require all 6 verified attributes (active salt(s), strength, dosage form, release profile, pack size, unit price) and always remind users to consult a prescribing doctor or licensed pharmacist.

---

## System Architecture

```mermaid
flowchart LR
    UI["Next.js App Router UI (Mobile-First, Zero Login)"] -->|"Consent + Redacted Upload / Demo"| API["FastAPI Backend"]
    UI -->|"Consent + 25s Voice or Text"| VOICE["POST /api/voice/pre-spend-pause"]

    API -->|"PDF/EXIF Derivative Redaction"| PRIV["Privacy Gate (PyMuPDF + Pillow)"]
    PRIV -->|"doc_ai.classify + extract"| DOCAI["Sarvam Document AI"]
    DOCAI -->|"Validated / Partial / Failed Rows"| ENG["Deterministic Engine (Zero LLM Math)"]

    ENG -->|"Auditable Findings"| PRISM["Sarvam Prism (routing_v1)"]
    PRISM -->|"HITL Draft Request"| LLM["Sarvam 105B"]
    LLM -->|"Optional Family Brief"| TTS["Bulbul v4-flash TTS"]

    VOICE -->|"<=30s Audio"| STT["Saaras v4 STT"]
    STT --> ENG2["Pre-Spend Runway Engine"]
    ENG2 --> PRISM
    PRISM --> LLM
    LLM --> TTS

    ENG -->|"Sanitized 24h TTL Sessions"| DB["SQLite (3 Tables, Zero PII)"]
    DOCAI -.->|"Usage & Latency"| DB
    PRISM -.-> DB
    LLM -.-> DB
    STT -.-> DB
    TTS -.-> DB
```

---

## Integrated Sarvam AI Products (5 Isolated Adapters)

| Product | Model / API | Role in PaisaWapas | Adapter File |
| :--- | :--- | :--- | :--- |
| **Document AI** | `doc_ai.classify` + `doc_ai.extract` | Auto-detects statement vs pharmacy/kirana bill and extracts structured schema rows | [doc_ai_adapter.py](backend/sarvam/adapters/doc_ai_adapter.py) |
| **Sarvam Prism** | `sarvam-prism` (`decisions.create`) | Calibrated `noul`/`choice`/`score` probabilities for finding triage (`routing_v1`) & pre-spend risk | [prism_adapter.py](backend/sarvam/adapters/prism_adapter.py) |
| **Sarvam 105B** | `sarvam-105b` (`chat.completions`) | Human-confirmed dispute drafts, vernacular pre-spend reflections, and family briefs | [llm_adapter.py](backend/sarvam/adapters/llm_adapter.py) |
| **Saaras STT** | `saaras:v4` (`speech_to_text.transcribe`) | Transcribes short (`<=30s`) code-mixed/Indic voice notes with finance `keyterms` | [stt_adapter.py](backend/sarvam/adapters/stt_adapter.py) |
| **Bulbul TTS** | `bulbul:v4-flash` (`text_to_speech.convert`) | Speaks vernacular pre-spend guidance and Family Audio Briefs across 11+ languages/Hinglish | [tts_adapter.py](backend/sarvam/adapters/tts_adapter.py) |

Every adapter logs latency, status, and `provider_reported` vs `local_estimate` usage to SQLite (`GET /api/telemetry`), surfaced in the UI **Telemetry** drawer.

---

## Privacy & Regulatory Grounding

- **True Derivative Redaction ([redactor.py](backend/privacy/redactor.py)):** Masks regex PII (`PAN`, 10-digit phones, 12+ digit account numbers, `IFSC`, emails) irreversibly in PDF content streams via `PyMuPDF`, strips EXIF/metadata on raster images (`ImageOps.exif_transpose`), and reports `redaction_check_status`. Raw uploads and voice audio are never stored in SQLite.
- **Short TTL & Immediate Wipe:** Sessions expire after `24h` (`expires_at`) and can be deleted immediately via `DELETE /api/sessions/{session_id}` (**Clear Session**).
- **Verified Regulatory Registry:** See [docs/regulatory_sources.md](docs/regulatory_sources.md) and [docs/ADRs.md](docs/ADRs.md). Rules without verified primary citations or whose effective date post-dates a transaction are blocked from statutory claims.

---

## Measured Evaluation Results

All numbers below were measured directly by running the checked-in evaluation scripts against live Sarvam APIs (no synthetic/extrapolated scores):

### 1. Live `Sarvam Prism` Evaluation ([eval_prism.py](backend/eval/eval_prism.py) — 25 Labelled Examples)
`python -m backend.eval.eval_prism --live` (5 items per category across English & `hi-IN`):

| Category | Precision | Recall | FPR | Action Accuracy | Calibration Note (`[0.00, 0.50)` / `[0.50, 0.90)` / `[0.90, 1.00]`) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `bill_overcharge` | `1.00` | `1.00` | `0.00` | `1.00` | Negatives `0.1247 -> 0.0`; Positives `0.7995 -> 1.0`, `0.9451 -> 1.0` |
| `fee_review` | `1.00` | `1.00` | `0.00` | `0.80` | Negatives `0.1189 -> 0.0`; Positives `0.7658 -> 1.0`, `0.9213 -> 1.0` |
| `pharma_comparison` | `1.00` | `1.00` | `0.00` | `1.00` | Negatives `0.0249 -> 0.0`; Positives `0.8453 -> 1.0`, `0.9024 -> 1.0` |
| `pre_spend_pause` | `1.00` | `1.00` | `0.00` | `1.00` | Negatives `0.0282 -> 0.0`; Positives `0.8211 -> 1.0`, `0.9444 -> 1.0` |
| `upi_autopay` | `1.00` | `1.00` | `0.00` | `1.00` | Negatives `0.0427 -> 0.0`; Positives `0.6836 -> 1.0` (0 above `0.90`) |

### 2. Live `Document AI` Extraction Benchmark ([eval_extraction.py](backend/eval/eval_extraction.py) — 3 Synthetic PDFs)
`python -m backend.eval.eval_extraction --live`:

| Synthetic PDF | Auto-Classified Type | Row Recall | Field Completeness | Numeric / Total Check | Latency |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `bank_statement_synthetic.pdf` | `bank_statement` (Match) | `1.00` (`11/11`) | `1.0000` | `amount_exact_match_rate = 1.00` | `10,813 ms` |
| `pharmacy_bill_synthetic.pdf` | `pharmacy_bill` (Match) | `1.00` (`3/3`) | `0.9333` (`unit_price = 0.6667`) | `declared_grand_total_match = true` | `7,405 ms` |
| `kirana_bill_synthetic.pdf` | `kirana_bill` (Match) | `1.00` (`4/4`) | `1.0000` | `declared_grand_total_match = true` | `7,563 ms` |
| **Malformed Downgrade Gate** | Bank + Pharma + Timeout | — | — | `confirmed_findings_count = 0`, `gate_passed = true` | Offline |

---

## Local Setup & Verification

### 1. Backend (FastAPI + Python 3.12)
```powershell
python -m venv backend/.venv
backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
copy .env.example .env
# Add SARVAM_API_KEY in .env
backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

### 2. Frontend (Next.js App Router)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

### 3. Tests & Benchmarks
```powershell
backend\.venv\Scripts\python.exe -m pytest -v
backend\.venv\Scripts\python.exe -m backend.eval.eval_prism --live
backend\.venv\Scripts\python.exe -m backend.eval.eval_extraction --live
cd frontend; npx tsc --noEmit; npm run lint; npm run build
```

---

## Deployment Notes (Render / Railway + Vercel)

- **Backend ([backend/Dockerfile](backend/Dockerfile)):** Build from repository root (`docker build -f backend/Dockerfile .`). Set env vars `SARVAM_API_KEY`, `ALLOWED_ORIGINS=https://<your-vercel-domain>`, and `DATABASE_PATH=/app/backend/data/paisa_wapas.db`.
- **Frontend (`frontend/` on Vercel):** Set Root Directory to `frontend` and configure `NEXT_PUBLIC_API_BASE_URL=https://<your-backend-domain>`.

---

## Known Honest Limitations

1. **Raster Image PII:** EXIF metadata is stripped on uploaded photos, but image pixels are not locally OCR-scanned prior to `Document AI` extraction; automated text-layer redaction applies to PDFs.
2. **Heuristic Merchant & Fee Rules:** Recurring debits and card/bank fee observations derived solely from statement rows never claim statutory illegality without external mandate/contract evidence.
3. **Single-Instance Persistence:** SQLite and the sliding-window in-memory rate limiter target single-node hackathon deployment rather than multi-region clustering.
