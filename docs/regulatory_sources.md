# Regulatory Sources Registry (`docs/regulatory_sources.md`)

> **Policy (`AGENTS.md` §2.1):** Only primary portals (`rbi.org.in`, `npci.org.in`, `nppaindia.nic.in`, `janaushadhi.gov.in`) are authoritative. Any circular ID, effective date, or provision not directly verified from a primary source is marked **`UNRESOLVED`** and must **not** be presented as established law in code or UI. Every verified rule is strictly gated by `transaction_date >= effective_date`.

---

## 1. RBI E-Mandate AFA Thresholds & Pre-Debit Framework (`rbi_emandate_afa`)
1. **Rule / Topic:** Processing of e-mandates for recurring transactions (AFA threshold ₹15,000; ₹1,00,000 for mutual funds, insurance premiums, and credit card bill payments; 24-hour pre-debit notification & opt-out)
2. **Official Source URL:** `https://www.rbi.org.in/` (RBI Notifications / Payment & Settlement Systems circulars)
3. **Circular / Direction / Reference Identifier:**
   - `DPSS.CO.PD.No.447/02.14.003/2019-20` (initial card e-mandate framework)
   - `CO.DPSS.POLC.No.S-518/02.14.003/2022-23` (`RBI/2022-23/73` — AFA limit raised to ₹15,000)
   - `CO.DPSS.POLC.No.S-882/02.14.003/2023-24` (AFA-free limit raised to ₹1,00,000 for MF, insurance, and credit card bill payments)
   - `CO.DPSS.POLC.No.S528/02-14-003/2024-25` (FASTag / NCMC auto-replenishment exempt from 24h pre-debit notification)
4. **Relevant Provision:** Registration and first transaction require Additional Factor of Authentication (AFA). Subsequent recurring debits up to ₹15,000 (or ₹1,00,000 for MF/insurance/credit-card payments) may execute without per-cycle AFA, subject to mandatory pre-debit notification at least 24 hours prior with opt-out/revocation mechanism (FASTag/NCMC replenishment exempt from 24h notice).
5. **Publication Date:** `2019-08-21` (base); `2022-06-16` (`S-518`); `2023-12-12` (`S-882`); `2024-08-22` (`S528`)
6. **Effective Date:** `2022-06-16` for `CO.DPSS.POLC.No.S-518/02.14.003/2022-23` (explicitly immediate per Para 3)
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`VERIFIED`** — **Crucial limitation:** A bank/card statement alone does **not** prove whether a pre-debit notification was sent or whether a mandate was authorized. PaisaWapas never marks statement-only recurring debits as regulatory breaches.

---

## 2. RBI Consolidated E-Mandate Master Direction (`rbi_emandate_2026_consolidated`)
1. **Rule / Topic:** Digital Payments – E-mandate Framework, 2026 (Consolidated Master Direction)
2. **Official Source URL:** `https://www.rbi.org.in/` (Notifications / Master Directions)
3. **Circular / Direction / Reference Identifier:** *Digital Payments – E-mandate Framework, 2026* (exact Master Direction serial number pending direct PDF inspection)
4. **Relevant Provision:** Consolidates recurring payment e-mandate instructions across cards, PPIs, and UPI, retaining one-time AFA registration, ₹15,000 threshold caps, and customer modification/revocation controls.
5. **Publication Date:** `2026-04-21`
6. **Effective Date:** Pending verification of exact transition/effective clause inside the consolidated PDF
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`UNRESOLVED`** — Do not cite specific 2026 clause numbers or override older effective-date checks until the consolidated Master Direction serial number and effective-date paragraph are directly inspected.

---

## 3. RBI Credit Card Past-Due 3-Day Threshold & Late Fee Rules (`rbi_credit_card_past_due_3day`)
1. **Rule / Topic:** Credit Card Past-Due Reporting to CICs (>3 days threshold) & Penal/Late Fee Computation
2. **Official Source URL:** `https://www.rbi.org.in/` (Master Direction – Credit Card and Debit Card – Issuance and Conduct Directions, 2022 & 2024 Amendment)
3. **Circular / Direction / Reference Identifier:**
   - Base: `RBI/2022-23/92` — `DoR.AUT.REC.No.27/24.01.041/2022-23`
   - Amendment: `RBI/2023-24/132` — `DOR.RAUG.AUT.REC.No.81/24.01.041/2023-24` (Para 9b/v, Para 8a, Para 9b)
4. **Relevant Provision:** Card-issuers must not report a credit card account as "past due" to Credit Information Companies (CICs) or levy penal charges unless the account remains past due for **more than three days**. However, days past due (DPD) and late-payment applicability are still computed from the **original payment due date**, and late fees may be levied only on the outstanding amount remaining post-due date (not the full statement total). **This is NOT a 3-day extension of the interest-free credit period**, which remains governed by issuer terms and forfeiture rules when prior balances are unpaid. Also mandates ₹500/calendar-day penalty if a closure request without dues is not closed within 7 working days (Para 8a).
5. **Publication Date:** `2022-04-21` (base); `2024-03-07` (amendment)
6. **Effective Date:** `2022-07-01` (base); `2024-03-07` (2024 amendment explicit effective date per Para 3)
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`VERIFIED`** — Applied strictly for informational reference on credit card late/penal fee observations; never described as an interest-free grace extension.

---

## 4. Bank SMS Alert & Routine Account Charges (`rbi_sms_alert_charges`)
1. **Rule / Topic:** Levying SMS Alert Charges on Actual Usage Basis
2. **Official Source URL:** `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=8597&Mode=0`
3. **Circular / Direction / Reference Identifier:** `RBI/2013-14/381` (`DBOD.No.Dir.BC.67/13.10.00/2013-14`)
4. **Relevant Provision:** Advises Scheduled Commercial Banks to levy SMS alert charges on customers based on actual usage of alerts (with reasonableness and equity) rather than arbitrary flat quarterly fees, while recognizing bank tariff schedules and customer account terms.
5. **Publication Date:** `2013-11-26`
6. **Effective Date:** `2013-11-26` (advisory/guideline — exact subsequent Master Direction consolidation status unverified)
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`UNRESOLVED`** (current binding Master Direction consolidation / bank-contract exceptions unverified). **Code/UI Rule:** Never classify an SMS charge, AMC, or bank fee as "illegal" or a "regulatory violation"; present it solely as a reviewable fee observation (`unverified` or `probable`) for the user to check against their bank's tariff schedule.

---

## 5. NPCI UPI AutoPay Mandate Lifecycle (`npci_upi_autopay`)
1. **Rule / Topic:** UPI AutoPay recurring mandate limits, 24-hour pre-debit notification, and user revocation
2. **Official Source URL:** `https://www.npci.org.in/` (UPI AutoPay Product & Guidelines)
3. **Circular / Direction / Reference Identifier:** NPCI UPI AutoPay operating guidelines (exact NPCI circular number & effective date pending direct PDF verification)
4. **Relevant Provision:** UPI AutoPay aligns with RBI e-mandate limits (₹15,000 PIN-free general; ₹1,00,000 MF/insurance/credit cards), requires at least 24-hour Pre-Debit Notification (PDN), and lets users pause, modify, or revoke mandates directly in their UPI app with UPI PIN.
5. **Publication Date:** Pending primary circular PDF verification
6. **Effective Date:** Pending primary circular PDF verification
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`UNRESOLVED`** — Reference `rbi_emandate_afa` (`CO.DPSS.POLC.No.S-518/02.14.003/2022-23`) for verified regulatory basis; never cite an unverified NPCI circular number.

---

## 6. NPPA DPCO 2013 Ceiling Prices (`nppa_dpco_2013`)
1. **Rule / Topic:** Drugs (Prices Control) Order, 2013 — Scheduled Ceiling Prices & Pharma Sahi Daam
2. **Official Source URL:** `https://nppaindia.nic.in/`
3. **Circular / Direction / Reference Identifier:** Drugs (Prices Control) Order, 2013 (DPCO, 2013) under Section 3 of the Essential Commodities Act, 1955
4. **Relevant Provision:** NPPA fixes ceiling prices for scheduled formulations (NLEM); retailers cannot sell scheduled formulations above notified ceiling price plus applicable local taxes/GST. Non-scheduled formulations are monitored for annual MRP increase limits. Consumers can verify ceiling prices via Pharma Sahi Daam / Pharma Jan Samadhan.
5. **Publication Date:** `2013-05-15` (exact Gazette notification date pending direct primary PDF check)
6. **Effective Date:** Pending direct primary Gazette check
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`UNRESOLVED`** — PaisaWapas does not assert statutory DPCO ceiling-price overcharging unless exact notified NLEM pack ceiling data is verified; pharmacy findings present factual unit-price comparisons only.

---

## 7. PMBJP Jan Aushadhi Reference Pricing (`pmbjp_jan_aushadhi`)
1. **Rule / Topic:** Pradhan Mantri Bhartiya Janaushadhi Pariyojana (PMBJP) Product & MRP Catalog
2. **Official Source URL:** `https://www.janaushadhi.gov.in/product.aspx`
3. **Circular / Direction / Reference Identifier:** PMBI Product Portfolio & MRP List (`janaushadhi.gov.in`)
4. **Relevant Provision:** Publishes official unit sizes and MRPs for generic medicines supplied via Jan Aushadhi Kendras. Informational price comparisons require strict 6-attribute alignment (active salt/FDC, strength, dosage form, release profile, pack size, unit paise) and a mandatory doctor/pharmacist consultation notice.
5. **Publication Date:** Rolling official catalog updates
6. **Effective Date:** Rolling catalog (`last_verified_at` tracked per SQLite catalog row)
7. **Last Verification Date:** `2026-12-25`
8. **Applicability, Assumptions & Verification Status:** **`VERIFIED`** (portal existence and product/MRP structure verified; per-medicine row prices in `jan_aushadhi_catalog` carry individual `source_url` and `last_verified_at` metadata).
