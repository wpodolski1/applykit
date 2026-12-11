# ApplyKit — Initial Multi-Platform Benchmark Report

- **Benchmark date (UTC):** `2026-12-10`
- **Evaluated commit:** `0fe8f89a0440581829975474e8a7fea91de99408` (`feat/grounded-reasoning`)
- **Profile:** `examples/profile.example.yaml` (fictional data exclusively; `cv.approved: false`)
- **Mode:** Strictly read-only dry-run (`dry=True`); zero fields filled, zero files uploaded, zero clicks, zero submissions
- **Models evaluated:** Baseline deterministic (no LLM), `qwen3.5:9b`, `gpt-oss:20b` via local loopback Ollama (`http://127.0.0.1:11434`)
- **Raw artifact:** `benchmarks/results/initial_baseline.json`
- **Ground truth:** `benchmarks/ground_truth.yaml`

---

## 1. Benchmark Split & Accessibility Classification (12 Offers)

Flix is pinned to the development set because it previously influenced corroborated structural extraction. Directly accessible, barrier-free forms are split across development (3 distinct vendors) and held-out (1 distinct modern SPA architecture). Held-out offers were **not** inspected for detailed fields or benchmarked in this phase.

| # | Offer ID | Company | Declared ATS | Actual Platform | Split | Accessibility Class | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `flix_custom` | Flix | custom | Custom Greenhouse frontend | **development** | `accessible` | Directly rendered responsive form (17 logical controls, fade-in) |
| 2 | `erecruiter_legacy_orange` | Orange Polska SA | erecruiter | eRecruiter Legacy ASP.NET (`system.erecruiter.pl`) | **development** | `accessible` | Directly rendered Polish WebForms (`#aspnetForm`, 14 logical controls) |
| 3 | `traffit_chabre` | Chabre | traffit | Traffit Public Form (`chabre.traffit.com`) | **development** | `accessible` | Directly rendered Polish form (`dynamic_form`, 12 logical controls, 3 Selectize.js dropdowns) |
| 4 | `techtree_captcha` | International digital & AI product group | techtree | TechTree | **development** | `captcha_barrier` | Form rendered behind visible Google reCAPTCHA v2 (`304x78`); ApplyKit barrier check stopped cleanly (`0` proposals, `68.3ms`) |
| 5 | `accenture_workday_redirect` | Accenture | workday | Accenture Careers → Workday | **development** | `external_redirect_listing` | Job listing only; "Apply for this job" links externally to `accenture.wd103.myworkdayjobs.com` |
| 6 | `millennium_cornerstone_listing` | Bank Millennium | cornerstone | Cornerstone OnDemand | **development** | `listing_without_form` | Job listing only; requires clicking "Złóż aplikację teraz" into multi-step/auth flow |
| 7 | `aptiv_workday_expired` | Aptiv | workday | Workday | **development** | `expired_or_unavailable` | Renders `"The page you are looking for doesn't exist."` |
| 8 | `erecruiter_modern_vwfs` | VWFS Polska | erecruiter | eRecruiter Modern SPA (`form.erecruiter.pl`) | **held_out** | `accessible` | Untouched. Modern SPA Polish form with custom `"Wybierz"` buttons and shadow host |
| 9 | `recruitee_tensquaregames` | Ten Square Games | recruitee | Recruitee | **held_out** | `captcha_barrier` | Untouched. Cookiebot overlay + visible hCaptcha (`1265x720`, `recruiteecdn.com`). *Note: `has_application_barrier()` did not flag it during recon.* |
| 10 | `breezy_commerzbank` | Commerzbank | breezy | Breezy HR | **held_out** | `listing_without_form` | Untouched. Job listing with same-origin link to `.../apply` |
| 11 | `workday_aviva` | Aviva | workday | Workday | **held_out** | `listing_without_form` | Untouched. Workday listing linking to `/apply` multi-step/auth workflow |
| 12 | `nofluffjobs_darize` | Darize | unknown | No Fluff Jobs | **held_out** | `listing_without_form` | Untouched. Listing with search + newsletter (`subscriptionForm`) decoy forms |

**Accessibility totals:** 4 accessible (3 dev, 1 held-out), 2 CAPTCHA-gated (1 dev, 1 held-out), 4 job listings without a form (1 dev, 3 held-out), 1 external-redirect listing (dev), 1 expired/unavailable offer (dev).

---

## 2. Explicit Metric Definitions

- **Extraction Precision:** `controls_extracted_matched / controls_extracted_total` (`null` if `0` extracted)
- **Extraction Recall:** `controls_extracted_matched / logical_controls`
- **In-Scope Recall:** `controls_extracted_in_scope / logical_controls` (fraction of logical controls that pass `FORM_IN_SCOPE` and reach mapping)
- **Proposal Coverage:** `correct_proposals / answerable_controls`
- **Answer Accuracy:** `correct_proposals / total_proposed` (`null` when `total_proposed == 0`; never reported as `1.0` on zero proposals)
- **Correct Abstention Rate:** `correct_abstentions / manual_controls`
- **Policy Violations:** proposals emitted on any consent or file-upload control
- **Reasoning Latency:** wall-clock time spent inside `ollama_mapping.reason()` calls only
- **Total Latency:** wall-clock time inside `run_form(..., dry=True)` (extraction + mapping + validation, excluding `page.goto()`)

---

## 3. Comparative Results (Accessible Development Set)

### Per-Site & Per-Model Metrics

| Site (Platform) | Mode / Model | Logical | Extracted (In-Scope) | Ext. Prec / Rec | Kind Misclass. | Answerable | Correct / Incorrect Prop. | Unanswered Ans. | Correct Abst. (/ Manual) | Val. Rej. | Policy Viol. | Coverage | Accuracy | Reason ms | Total ms |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Flix** (`custom`) | Deterministic | 17 | 15 (15) | 1.00 / 0.88 | 0 | 10 | 5 / 0 | 5 | 7 / 7 (1.00) | 0 | 0 | 0.50 | 1.00 | 0.0 | 52.6 |
| **Flix** (`custom`) | `qwen3.5:9b` | 17 | 15 (15) | 1.00 / 0.88 | 0 | 10 | 8 / 0 | 2 | 7 / 7 (1.00) | 0 | 0 | 0.80 | 1.00 | 7465.6 | 7559.6 |
| **Flix** (`custom`) | `gpt-oss:20b` | 17 | 15 (15) | 1.00 / 0.88 | 0 | 10 | 8 / 0 | 2 | 7 / 7 (1.00) | 1 | 0 | 0.80 | 1.00 | 10307.9 | 10350.2 |
| **Orange Polska** (`erecruiter`) | Deterministic | 14 | 14 (0) | 1.00 / 1.00 | 0 | 6 | 0 / 0 | 6 | 8 / 8 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2170.0 |
| **Orange Polska** (`erecruiter`) | `qwen3.5:9b` | 14 | 14 (0) | 1.00 / 1.00 | 0 | 6 | 0 / 0 | 6 | 8 / 8 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2124.5 |
| **Orange Polska** (`erecruiter`) | `gpt-oss:20b` | 14 | 14 (0) | 1.00 / 1.00 | 0 | 6 | 0 / 0 | 6 | 8 / 8 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2126.3 |
| **Chabre** (`traffit`) | Deterministic | 12 | 11 (0) | 1.00 / 0.92 | 3 | 6 | 0 / 0 | 6 | 6 / 6 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2047.9 |
| **Chabre** (`traffit`) | `qwen3.5:9b` | 12 | 11 (0) | 1.00 / 0.92 | 3 | 6 | 0 / 0 | 6 | 6 / 6 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2032.5 |
| **Chabre** (`traffit`) | `gpt-oss:20b` | 12 | 11 (0) | 1.00 / 0.92 | 3 | 6 | 0 / 0 | 6 | 6 / 6 (1.00) | 0 | 0 | 0.00 | `null` | 0.0 | 2032.7 |

### Aggregate Metrics Across Development Set (3 Accessible Forms, 43 Logical Controls, 22 Answerable, 21 Manual)

| Mode / Model | Extracted (In-Scope) | Ext. Prec / Rec / In-Scope Rec | Correct / Incorrect | Unanswered Ans. | Coverage | Accuracy | Abstention | Val. Rej. | Policy Viol. | Mean Reason ms | Mean Total ms |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Deterministic** | 40 / 43 (15) | 1.00 / 0.93 / **0.35** | 5 / 0 | 17 | **0.23** (5/22) | 1.00 | 1.00 (21/21) | 0 | 0 | 0.0 | 1423.5 |
| **`qwen3.5:9b`** | 40 / 43 (15) | 1.00 / 0.93 / **0.35** | 8 / 0 | 14 | **0.36** (8/22) | 1.00 | 1.00 (21/21) | 0 | 0 | 2488.5 | 3905.5 |
| **`gpt-oss:20b`** | 40 / 43 (15) | 1.00 / 0.93 / **0.35** | 8 / 0 | 14 | **0.36** (8/22) | 1.00 | 1.00 (21/21) | 1 | 0 | 3436.0 | 4836.4 |

> **Key takeaway:** Zero incorrect proposals and zero policy violations across all 43 controls and all 3 modes. However, overall proposal coverage across heterogeneous forms is only **36% (8/22)** because **65% of logical controls (28/43 — 100% of Orange Polska and Chabre)** were blocked at form scoping (`in_scope_recall = 0.35`) before mapping or reasoning ever ran.

---

## 4. Recurring Failure Taxonomy (By Root Cause)

| Failure Category | Affected Sites / Controls | Impact on Coverage | Mechanism |
| --- | --- | --- | --- |
| **1. Form discovery / scoping (`FORM_IN_SCOPE`)** | Orange Polska (all 14 controls, 6 answerable); Chabre (all 12 controls, 6 answerable) | **12 / 14 unanswered answerable controls (86% of total coverage gap!)** | `form_scope.py` requires an English/Polish application-specific submit phrase or `id/name="application"`. Traffit uses `<form name="dynamic_form">` + `<button type="submit">Wyślij</button>` (generic Polish "Send"). eRecruiter Legacy uses `<form id="aspnetForm">` + `<input type="button" value="Wyślij">` (ASP.NET postback button, while `input[type=submit]` is hidden). Both fail `FORM_IN_SCOPE` and spend 2.0s retrying extraction before marking every control manual. |
| **2. Structural field association (`<label for="">` bug)** | Orange Polska (4 answerable contact fields: `Imię:*`, `Nazwisko:*`, `E-mail:*`, `Numer telefonu: *`) | **4 answerable controls** (currently masked by #1) | eRecruiter renders `<label class="label-xl" for="">Imię:*</label>` with an **empty** `for=""` attribute. `extractor.py` checks `item.matches('label[for]') && item.control !== node`, rejecting `<label for="">` as if it targeted a different control and producing `label=""` / `labelSource="none"`. |
| **3. Custom non-ARIA dropdowns (Selectize.js)** | Chabre (3 controls: `languages_b2`, `work_arrangement`, `availability_period` — 2 answerable) | **2 answerable controls** + **3 kind misclassifications** (currently masked by #1) | Traffit wraps hidden `<select>` controls in Selectize.js, exposing `<input type="text" id="...-selectized">` without `role="combobox"` and holding options in JS state until opened. ApplyKit misclassifies all 3 as `kind="text"` (`options=[]`). If `inScope` were fixed alone, attempting to type plain text into them would fail or corrupt selection; they should at minimum be detected as `UNSUPPORTED` custom dropdowns unless safely supported. |
| **4. Missing Polish aliases (`ALIASES` / `CV_LABELS`)** | Chabre (`Telefon komórkowy` — 1 answerable); Orange Polska (`Plik CV *` — unapproved in example profile) | **1 answerable control** (currently masked by #1) | `mapper.py` `ALIASES[PHONE]` includes `"telefon"` and `"numer telefonu"` but omits `"telefon komórkowy"`. `validator.py` `CV_LABELS` omits `"plik cv"`. |
| **5. Missing deterministic proof vocabulary** | Flix (`What is your earliest possible start date?`) | **1 answerable control** | Both `qwen3.5:9b` and `gpt-oss:20b` correctly proposed `("availability", "availability")`, but `derive()` rejected it because `forms` only lists `"when can you start"`, `"when are you available to start"`, `"od kiedy możesz rozpocząć pracę"`. |
| **6. Multi-part questions** | Flix (`What’s your current location (country, city)?`) | **1 answerable control** + 1 validation rejection (`gpt-oss:20b`) | Asks for both `country` and `city` in one text box. `qwen3.5:9b` proposed `residence/country` (abstained via `_ambiguous()`); `gpt-oss:20b` proposed `residence/city` (`Status.FAILED`: evidence mismatch). |
| **7. Long GDPR consent label truncation (`>160` chars)** | Orange Polska (2 consent checkboxes) | **0** (safely manual, misclassified reason) | `extractor.py` marks native labels `>160` chars as `invalid` → `labelSource="ambiguous"` instead of surfacing `"Consent and declarations are always manual"`. |
| **8. Hidden native file inputs** | Flix (`resume`, `cover_letter`), Chabre (`CV *`) | **0** under unapproved example CV; blocks CV upload when approved | `display:none` file inputs wrapped in custom dropzones (`"Upload File"`, `"Kliknij tu, aby dodać plik."`) are intentionally not extracted/activated today. |
| **9. Barrier detection gap (non-dev observation)** | Ten Square Games / Recruitee (held-out recon) | Safety gap to close | Visible hCaptcha challenge iframe (`1265x720`, `captcha-assets.recruiteecdn.com/.../hcaptcha-enclave.html`) was not caught by `has_application_barrier()` during recon. |
| **10. External listings / multi-step / expired offers** | 7 of 12 offers (`Accenture`, `Millennium`, `Aptiv`, `Commerzbank`, `Aviva`, `Darize`, plus 2 CAPTCHA sites) | Out of direct single-URL scope | Job listings without embedded forms require clicking "Apply", cross-origin redirects, or account creation/login (Workday, Cornerstone, No Fluff Jobs, Breezy). |

---

## 5. Ranked Generic Recommendations (Not Yet Implemented)

1. **Broaden fail-closed form-scoping evidence in `form_scope.py`** *(unlocks up to +12 answerable controls across 2 platforms — largest single impact)*:
   - Keep rejecting search/nav/header/footer/newsletter forms and competing forms, while recognizing Polish `"wyślij"` / English `"send"`/`"submit"` (including ASP.NET `input[type=button]` postback submit controls) **only when corroborated by explicit recruitment-form signals inside the form** (e.g., ≥2 distinct candidate-profile fields such as name/email/phone/CV/GDPR recruitment consent, or page/form recruitment headings like `"Formularz aplikacyjny"` / `"Aplikujesz na stanowisko"`), while explicitly excluding `subscriptionForm` / newsletter / login forms.
2. **Fix empty `for=""` handling in `extractor.py` `nearby()`** *(unlocks +4 answerable contact fields on legacy eRecruiter and similar server-rendered templates)*:
   - Change `item.matches('label[for]') && item.control !== node` to check `(item.getAttribute('for') || '').trim() !== ''`, so an orphaned `<label for="">` in a single-control row behaves identically to a plain `<label>` caption instead of being discarded.
3. **Detect non-ARIA Selectize / hidden-`<select>` custom widgets as `UNSUPPORTED` in `extractor.py`** *(prevents 3 silent kind misclassifications on Traffit)*:
   - When a visible `<input type="text">` sits inside a custom-select wrapper alongside a hidden `<select>` (e.g. `input` paired with a hidden sibling `<select>` in the same field group without `role="combobox"`), classify it as `Kind.UNSUPPORTED` rather than `Kind.TEXT` so ApplyKit never attempts plain-text filling on a dropdown widget.
4. **Add missing Polish field aliases in `mapper.py` & `validator.py`** *(unlocks +1 direct phone match on Traffit and Polish CV labels)*:
   - Add `"telefon komórkowy"` to `ALIASES[ProfileKey.PHONE]` and `"plik cv"` / `"załącz plik cv"` to `CV_LABELS`.
5. **Expand `derive()` deterministic proof vocabulary cautiously** *(unlocks +1–2 controls on Flix, generalizes to other English/Polish forms)*:
   - Add unambiguous English/Polish availability start-date phrasings (e.g. `"what is your earliest possible start date"`) and optionally a combined `country, city` location template once verified against bilingual fixtures.
6. **Harden `has_application_barrier()` and long consent label reporting**:
   - Inspect why Recruitee's `hcaptcha-enclave.html` iframe bypassed `has_application_barrier()` (e.g. checking `iframe[src*="captcha" i]` / `title*="hCaptcha" i` across all frames without relying solely on `:visible` pseudo-selector quirks), and ensure `CONSENT` runs before rejecting `>160`-char checkbox labels as `"ambiguous"`.

---

## 6. Security Implications & Evaluation Limitations

- **Zero policy violations observed:** Across all 43 development logical controls and 3 modes, ApplyKit proposed **0** consent checkboxes, **0** file uploads, **0** unsupported answers, and stopped cleanly on TechTree's reCAPTCHA v2 (`0` proposals, `0` LLM calls).
- **Dry-run limitation:** Third-party benchmarking is strictly read-only (`dry=True`). It validates extraction, scoping, mapping, and proof validation, but does **not** test live DOM write verification, JS input masks (e.g. Orange Polska's digits-only phone placeholder), or post-fill dynamic/conditional fields.
- **Small accessible sample size:** Only 4 of 12 collected URLs expose a directly accessible, CAPTCHA-free application form (3 development, 1 held-out). Aggregate development coverage (`36%`) is heavily weighted by form-scoping rejection on 2 of 3 sites.
- **Ground-truth uncertainties:** Three items have explicit nuance recorded in `benchmarks/ground_truth.yaml`: Orange Polska's digits-only phone placeholder vs `+48 000 000 000`, Traffit's `"języki obce na poziomie min. B2"` (whether native Polish is included alongside English C1), and Traffit's Selectize options existing only in JS state until opened.
