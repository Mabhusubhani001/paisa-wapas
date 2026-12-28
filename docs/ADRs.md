# Architecture Decision Records (`docs/ADRs.md`)

---

## ADR-001: Zero-LLM-Math Integer Paise Deterministic Engine
- **Context:** LLMs frequently miscalculate sums, GST, compounding, and unit prices, which destroys trust in personal finance software.
- **Alternatives:**
  1. Ask `Sarvam 105B` to compute totals and savings inside prompt output.
  2. Perform arithmetic in Python using IEEE-754 `float`.
  3. Perform 100% of arithmetic in pure Python using `int` paise and `decimal.Decimal` (`ROUND_HALF_UP`).
- **Chosen Approach:** Option 3 (`backend/engine/`), rejecting `float`/`bool` inputs via `TypeError` in `rupees_to_paise` and storing separate `one_time_observed_paise`, `recurring_cycle_paise`, `annualised_estimate_paise`, and `illustrative_sip_10yr_paise` fields.
- **Consequences:** Bit-for-bit reproducible calculations across runs and zero hallucinated rupee figures; requires strict schema parsing at the `Document AI` boundary.
- **Validation Status:** Verified via `backend/tests/unit/test_money_and_sip.py` and `test_autopay_detector.py`.

---

## ADR-002: Lean 3-Table SQLite Schema with 24-Hour TTL & Zero-PII Persistence
- **Context:** A 5-day hackathon sprint requires fast local dev, trivial single-container deployment, and strict privacy hygiene without operational overhead.
- **Alternatives:**
  1. External PostgreSQL + Redis + object storage.
  2. Lean 3-table SQLite (`jan_aushadhi_catalog`, `audit_sessions`, `telemetry_logs`) with 24h TTL expiry purge and zero raw-file/PII storage.
- **Chosen Approach:** Option 2 (`backend/db/sqlite.py`), purging expired `audit_sessions` on app startup and on every session read/write, plus user-triggered `DELETE /api/sessions/{session_id}`.
- **Consequences:** Zero external database provisioning overhead and bounded data retention; assumes single-node backend deployment during the hackathon sprint.
- **Validation Status:** Verified via `backend/tests/integration/test_health.py` and `test_audit_api.py`.

---

## ADR-003: True Derivative PDF/Image Redaction vs. Visual Overlays
- **Context:** HTML Canvas overlays over PDFs leave underlying PDF text streams and EXIF metadata intact when sent to external APIs.
- **Alternatives:**
  1. Browser-only visual black boxes over a preview.
  2. Irreversible server-side derivative redaction using `pymupdf` (`add_redact_annot` + `apply_redactions` + metadata wipe) and Pillow pixel re-encoding (stripping EXIF/info), followed by an automated post-redaction regex check (`redaction_check_status`).
- **Consequences:** Removes selectable text-layer PII and metadata on derivative copies and warns honestly (`residual_pattern_detected`) if regex patterns remain; honestly discloses that raw image pixels without text layers are not locally OCR-verified pre-Sarvam.
- **Validation Status:** Verified via `backend/tests/unit/test_redactor.py`.

---

## ADR-004: In-Process Sliding-Window Rate Limiter
- **Context:** Public hackathon demo endpoints calling paid Sarvam APIs must be protected against accidental loops or abuse without adding Redis.
- **Alternatives:**
  1. Redis-backed rate limiter.
  2. Lightweight `asyncio.Lock` + per-IP `deque` sliding-window middleware/helper (`SlidingWindowRateLimiter`).
- **Consequences:** Zero extra infra; protects single-worker backend cleanly, though limits reset on process restart and do not share across multi-instance replicas.
- **Validation Status:** Verified via `backend/tests/integration/test_audit_api.py::test_rate_limiter_blocks_excess_requests`.

---

## ADR-005: Isolated Sarvam Protocol Adapters & `routing_v1` Hypothesis Thresholds
- **Context:** PaisaWapas integrates 5 Sarvam products (`Document AI`, `Prism`, `105B`, `Saaras`, `Bulbul`), each with distinct SDK contracts, error modes, and latency profiles.
- **Alternatives:**
  1. Call `sarvamai` directly inside FastAPI route handlers.
  2. Wrap each Sarvam product behind a Python `Protocol` in `backend/sarvam/adapters/` with timeouts, failure fallback, and explicit `provider_reported` vs. `local_estimate` telemetry; store Prism thresholds (`0.90`, `0.50`) as configurable hypotheses (`PRISM_HIGH_THRESHOLD`, `PRISM_MID_THRESHOLD`) pending empirical evaluation in `eval_prism.py`.
- **Consequences:** Enables deterministic failure simulation tests without network calls and keeps AI triage clearly separated from deterministic math.
- **Validation Status:** All 5 protocol adapters (`DocumentAIProtocol`, `PrismProtocol`, `LLMGuidanceProtocol`, `STTProtocol`, `TTSProtocol`) implemented and verified against mocked failure simulations, live Sarvam endpoints, and `eval_prism.py --live`.

---

## ADR-006: Schema-Routing Auto-Classification (`doc_type="auto"`)
- **Context:** Requiring users to select `bank_statement` vs `pharmacy_bill` vs `kirana_bill` before uploading caused misrouted schemas (e.g., uploading a receipt photo under the default statement option yielded 0 line items).
- **Alternatives:**
  1. Keep strict manual dropdown selection.
  2. Default to `doc_type="auto"` using `doc_ai.classify` to route into the transaction vs. itemized-invoice extraction schema, while retaining manual override in the selector.
- **Chosen Approach:** Option 2 (`backend/sarvam/adapters/doc_ai_adapter.py`).
- **Consequences:** Eliminates upload friction and wrong-schema silent zeroes on real household receipts; adds one `classify` poll step before `extract`.
- **Validation Status:** Verified across 3/3 checked-in synthetic PDFs (`eval_extraction.py --live`) and real uploaded bill photos.

---

## ADR-007: Voluntary Pre-Spend Pause Assistant with Seamless Text Fallback
- **Context:** A browser PWA cannot technically intercept or block external UPI, card, or banking apps (`GPay`, `PhonePe`, `Paytm`), and browser mic access may be denied or unavailable.
- **Alternatives:**
  1. Voice-only modal claiming payment interruption.
  2. Dual-input (`MediaRecorder` <= 25s clip + instant text fallback) framed strictly as a voluntary reflection tool, pairing deterministic integer-paise runway math with `Prism`, `105B`, and `Bulbul`.
- **Consequences:** Preserves 100% regulatory/product honesty, guarantees graceful fallback when mic or voice models fail, and fits REST STT 30-second limits cleanly.
- **Validation Status:** Verified via `backend/tests/unit/test_pre_spend_engine.py`, `test_stt_tts_adapters.py`, `test_voice_api.py`, and live `Saaras`/`Prism`/`105B`/`Bulbul` checks.

---

## ADR-008: Native-Script + English Loanword Prompts for `enhi` Hinglish TTS
- **Context:** Live `105B` + `Bulbul` smoke testing revealed that passing `target_language="enhi"` without explicit script guidance caused `105B` to occasionally drift to Marathi on English inputs, while pure Romanized Hinglish degrades `Bulbul v4-flash` pronunciation.
- **Alternatives:**
  1. Pass bare `"enhi"` code directly in LLM JSON payloads.
  2. Map language codes via explicit `_LANGUAGE_LABELS` instructing Devanagari Hindi + everyday Latin English finance terms (`budget`, `UPI`, `EMI`, `SIP`) for `enhi`.
- **Consequences:** Consistent Hinglish output with clean `simran_enhi_customer` synthesis.
- **Validation Status:** Live-verified via `run_pre_spend_pause` smoke check (`105B` + `Bulbul v4-flash`).
