# Implementation plan

## Outcome and authority

Deliver one local CLI workflow: load a candidate profile, open one authorized
application URL, map and fill supported Polish/English fields, upload an approved
CV, verify the result, and leave the visible browser open for manual submission.

```sh
uv run job-agent "https://example.com/apply"
uv run job-agent "https://example.com/apply" --dry-run
```

`AGENTS.md` is authoritative, especially its privacy and security rules. This plan
defines implementation order and acceptance criteria; it does not authorize an
agent to weaken those rules. Implement the work packages below, not another plan.

## Starting point

- Python 3.13, `uv_build`, distribution/import package `job`.
- `src/job/__init__.py` contains only a greeting; the current command is `job`.
- No application dependencies or tests; README is empty.
- `.gitignore` does not yet protect candidate data.

Keep `src/job/` and the existing distribution name. Replace the greeting entry
point with `job-agent = "job.cli:main"`; do not retain a redundant `job` command.
Add focused modules as needed, not empty scaffolding.

## First-release boundary

- One URL, one YAML profile, one approved CV, one visible browser session.
- Python, uv, Playwright, Pydantic, PyYAML, LangChain with Ollama, pytest and Ruff.
- Native text/email/tel/number inputs, textareas, single/multiple selects, radio
  groups, non-consent checkboxes and file inputs.
- **Custom widgets are in scope:** an accessible ARIA combobox controlling a
  listbox with identifiable options, for single or multiple selection.
  Autocomplete is supported only when a locally resolved value exposes options
  in that same pattern. Verify the selected value; never treat typed search text
  as a completed selection.
- Arbitrary custom widgets, inaccessible options, closed shadow roots and complex
  embedded application flows are reported as unsupported, not silently skipped.
  Include a custom-widget fixture that proves this boundary.
- Handle a bounded dynamic-field refresh, not an unrestricted navigation loop.
- No automatic login, CAPTCHA handling, submission, legal/marketing/privacy
  consent, application tracking, CV tailoring, RAG, database, frontend,
  LangGraph or autonomous browser agent.

The local bilingual fixture is the release target. Do not claim support for a
recruitment platform until separately verified with user authorization.

## Shared contracts

Define these with Pydantic and explicit enums in `src/job/schemas.py`. Keep
extraction, mapping, validation and execution separate; do not build a plugin
framework or a general browser-action language.

| Contract | Required content and invariant |
| --- | --- |
| Candidate profile | Contact, country/city, links, programming/technical skills, languages with proficiency, education, experience, availability/notice period, contract type, compensation with currency/period, work arrangement, full/part-time preference, CV path/approval and approved FAQ answers. Unknown values stay absent. |
| Field snapshot | Snapshot-scoped field ID, frame and top-level origins, known form destination, label/accessibility metadata, kind, required state, bounded context and option IDs/labels. Browser locators stay local and outside model output. |
| Mapping proposal | Field ID, allowlisted profile key, optional option ID(s), and `review_required`. No personal values, generated selectors, paths, URLs, code, explanations or confidence-based approval. |
| Validated action | Locally resolved value plus a closed operation: fill text, select option(s), set checked state or upload approved CV. Created only by Python validation against the current snapshot and authorization. |
| Field result | Field ID, safe display name, proposed profile key, status and reason. Distinguish filled/verified, unresolved, unsupported, review-required and validation failure; never report an attempted action as verified. |

- Maintain an explicit registry of permitted profile keys and typed local
  formatting rules. Structured experience/education must not become invented
  prose. FAQ answers must be explicitly present and approved.
- Exclude CV paths, approval flags and authorization settings from model-visible
  keys. Handle file inputs through a dedicated local upload policy.
- Metadata sent to the model excludes existing field values, profile values,
  CV content, credentials and raw HTML. Bound and sanitize labels/context;
  treat remaining webpage text as untrusted data, not instructions.
- Schema-valid output is not permission to act. Reject unknown/stale IDs, keys,
  options, incompatible types and conflicting/duplicate assignments. Skip
  ambiguous, missing-value or review-required mappings.
- Origin approval covers exact scheme/host/port, including top-level page, frame
  and known form destination. The supplied URL authorizes its origin; redirects
  and other unexpected origins/destinations require explicit user approval
  before data entry. Refusal or unavailable approval fails closed.
- Recheck origin, destination and field identity immediately before each write.
  Unknown destinations and unsafe controls remain manual. Filling itself can
  send data to the site; explain this before requesting authorization.
- Only the configured, explicitly approved CV may be uploaded. Resolve its path
  relative to the profile directory; reject traversal, symlink escape, missing
  files and alternate page/model-supplied paths.
- Never press Enter, invoke submission or use generic click actions. Custom
  interaction is restricted to validated widget controls/options; legal,
  marketing and privacy controls always remain manual.

## Ordered work packages

Execute in order. Each package must leave a working, tested increment and update
README usage/limitations where behavior changes. The next agent should read the
implementation and relevant tests rather than assume this plan reflects progress.

### P1 — Profile loading and runnable CLI

**Status:** Implemented — strict profile validation, local value resolution, CV
approval and a CLI that validates configuration without opening a browser.

**Depends on:** nothing.
**Primary files:** `pyproject.toml`, `.gitignore`, `src/job/{__init__,cli,config,schemas}.py`,
`examples/profile.example.yaml`, `tests/test_config.py`, `README.md`.

- Replace the greeting command. Add runtime dependencies when used and dev tools
  now; generate `uv.lock` with uv and include it in the implementation changes.
- Implement strict YAML/profile validation, the approved-key registry and local
  value resolution. YAML must not construct arbitrary Python objects.
- Support positional URL, `--profile` (default `private/profile.yaml`) and
  `--dry-run`. Configure Ollama endpoint/model and browser executable through
  configuration, not hardcoded machine paths. Remote inference must be explicit.
- Ignore `private/`, secrets, browser state and sensitive artifacts. Provide only
  fictional example data; document CV approval and path resolution.
- Reject invalid input with useful, value-redacted errors. Do not create a
  pretend-success fill command before the browser pipeline exists.

**Acceptance:** config tests cover all profile categories, missing optional
values, invalid compensation, unsafe YAML and rejected CV paths. CLI help works;
valid profile loading and invalid configuration have deterministic outcomes.

### P2 — Read-only extraction and deterministic dry-run

**Status:** Implemented — visible-browser extraction, bilingual deterministic
matching and a redacted dry-run verified against the local fixture.

**Depends on:** P1.
**Primary files:** `src/job/{browser,extractor,mapper,pipeline,cli}.py`,
`tests/fixtures/`, `tests/test_extractor.py`, `tests/test_mapper.py`,
`tests/test_pipeline.py`.

- Open a visible Playwright browser. Document a working NixOS browser/runtime
  setup and configurable executable path; do not require sudo or assume a
  conventional Playwright browser installation.
- Build a local bilingual fixture with every in-scope native control, custom
  combobox/listbox examples, consent controls and a submission counter.
- Extract metadata with accessible labels and stable local locators. Generate
  snapshot-scoped IDs; identify frames and destinations. Report unsupported
  controls explicitly.
- Match obvious Polish/English fields deterministically. Keep ambiguous fields
  unresolved until P4; never guess missing values.
- Wire `--dry-run` through profile → extraction → mapping → redacted report.
  No filling, checked-state changes, uploads or submission. Do not open widgets
  to discover hidden options in dry-run; report unavailable options.

**Acceptance:** extraction and mapping tests assert identities, options and
ambiguity handling. A real-browser dry-run test proves fixture values, selected
states, file inputs and submission count are unchanged; output has no candidate
values. Document that read-only navigation may still issue network requests.

### P3 — Validated native filling and approved upload

**Status:** Implemented — native controls and approved CV upload are validated,
read back, and left in the browser for manual review.

**Depends on:** P2.
**Primary files:** `src/job/{validator,executor,browser,pipeline,cli}.py`,
`tests/test_validator.py`, `tests/test_executor.py`, `tests/test_pipeline.py`.

- Implement authorization and validation before any personal data can be written.
  Keep the validator free of browser mutations; executor accepts validated
  actions only and rechecks live browser state.
- Fill native controls using typed Playwright operations. Checked states and
  select choices require explicit compatible profile values; required status
  never implies consent or a fabricated answer.
- Upload only the approved CV, rechecking path and authorization at execution.
- Read back supported values/states and report mismatches. Leave unresolved and
  unsafe fields untouched.
- Keep the browser alive for human review until the user explicitly ends the
  session; do not close it merely because the fill function returned.

**Acceptance:** browser tests verify native values, radio/checkbox states,
multi-selects and the approved file. Negative cases cover unknown mappings,
invalid options, unapproved/alternate uploads, unexpected origins, cross-origin
frames, changed destinations and navigation between mapping and execution.
Consent controls remain unchanged and no application is submitted. The same
pipeline under `--dry-run` performs zero writes/uploads.

### P4 — Local semantic mapping

**Status:** Implemented — LangChain/Ollama maps only eligible unresolved fields,
with bounded structured output checked by the existing Python validator.

**Depends on:** P3.
**Primary files:** `src/job/{mapper,config,pipeline}.py`, `tests/test_mapper.py`,
`tests/test_validator.py`.

- Add LangChain's Ollama integration with Pydantic structured output for unresolved
  supported fields only. Send sanitized metadata and approved key descriptions,
  never the candidate profile or its values.
- Validate model proposals through the same P3 boundary as deterministic mappings.
  Do not allow the model to override deterministic results or authorization.
- Bound model request duration and output size. Invalid responses, unavailable
  Ollama or timeouts leave affected fields unresolved and are reported; retain
  valid deterministic results without inventing fallback answers.
- Document configurable model/endpoint and explicit remote-inference opt-in.

**Acceptance:** mocked responses cover valid Polish/English mappings, malicious
page instructions, unknown keys/IDs/options, duplicates, malformed output,
review-required results and provider failure. Assert the captured model payload
contains no fictional candidate secrets. Live Ollama tests are opt-in only.

### P5 — Bounded custom widgets and dynamic fields

**Status:** Implemented — bounded ARIA select/autocomplete handling, live
option verification and one guarded refresh/remap pass.

**Depends on:** P4.
**Primary files:** `src/job/{extractor,executor,pipeline}.py`,
`tests/fixtures/`, `tests/test_executor.py`, `tests/test_pipeline.py`.

- Implement only the ARIA combobox/listbox contract defined above, including
  single selection, multi-selection and autocomplete. Restrict option
  activation to the owning widget and validated option IDs; never use Enter.
- When autocomplete needs search text, use only a validated local profile value.
  Re-extract revealed options and validate the final selection before acting.
- Allow one refresh/remap pass after the initial fill pass, with explicit browser
  timeouts. Invalidate stale actions, do not replay completed writes/uploads,
  and report controls still changing after the bound.
- Revalidate authorization after every navigation or frame/destination change.
  Stop on authentication, CAPTCHA or anti-bot barriers.

**Acceptance:** browser fixtures prove each supported custom-widget variant,
selected-value verification and a dependent field appearing after selection.
Tests reject stale options, unrelated listboxes, unsupported widgets and a
dynamic redirect to an unapproved origin. Submission count remains zero.

### P6 — Release proof and agent handoff

**Status:** Implemented — both installed CLI modes exercised against the local
bilingual fixture and mock Ollama HTTP API. The fill process stays alive for
review. Live Ollama and third-party recruitment sites are not release checks.
Ollama inference uses a separate worker thread from Playwright's sync driver.

**Depends on:** P5.
**Primary files:** `tests/test_cli.py`, `tests/test_pipeline.py`, `README.md`.

- Run the complete extraction-to-fill workflow on the bilingual local fixture,
  with mocked model responses, before any real recruitment site.
- Exercise both primary commands, approved upload and the manual-review lifecycle.
  Check visible browser behavior, not just mocked Playwright calls.
- Document installation, NixOS browser setup, Ollama configuration, profile/CV
  approval, origin approvals, dry-run, supported widgets and concrete limitations.
- Report completed packages, actual checks and any environment blockers. Do not
  mark a package complete on the strength of scaffolding or mock-only browser tests.

**Acceptance:** a fresh checkout can follow README to run the fixture workflow.
Run `uv run pytest`, `uv run ruff check .` and `uv run ruff format --check .` for
the release gate. Tests require neither real candidate data nor live Ollama.
There is evidence that fields were verified, only the approved CV was uploaded,
consent was untouched, no submission occurred and the browser stayed open for
manual review.

## Integration finding — Flix job application

Read-only inspection with system Chromium found the 12 reported visible
controls in the main document's application form, not in an embedded ATS.
Eleven used a plain `h6` next to a control wrapper; their placeholders
repeated the question. None had a native or ARIA name. Computed styles showed
the headings were `display:none`: the visible prompt was the placeholder.
Two wrappers also contained a hidden input. The privacy checkbox had a
zero-size input and a visible native label. File inputs and styled native
radios were hidden. Additional frames and a shadow host appeared, but did not
supply the twelve controls.

The previous extractor read native/ARIA names or title, and retained placeholder
separately. The validator rejected an empty label **before** semantic mapping.
Waiting longer or calling Ollama more often did not address that mismatch.
The regression target is a one-control caption row plus fail-closed conflicting
evidence, not a selector for this site. This is inspection evidence, not proof
that a live application can or should be filled or submitted.

With the fictional example profile and system Chromium, the live dry run
reported 12 controls: five deterministic proposals (first name, last name,
email, phone and LinkedIn), six other identified prompts left manual, and
one manual privacy checkbox. The supplied baseline had 11 unlabelled fields
and one manual consent field. No live fill, upload or submission was tested.
Next: dry-run an authorized posting with a dynamically mounted application in
a distinct-origin frame; verify refusals on the local two-origin fixture.

## Experimental milestone — grounded contextual answers

The first-release exclusion of LangGraph still describes the baseline. The
opt-in `--reasoning` mode adds a bounded classify → interpret (if needed) →
validate graph. Derived actions return to the same guarded browser executor;
drafts return to the terminal only. See README for the proof vocabulary, local
model configuration and reproducible comparison. No changes to private profiles
are required. The baseline semantic validator checks key and control compatibility,
not the contextual entailment enforced by the new mode.

Release evidence: 122 tests passed; Ruff lint and format checks passed. On the
15-control loopback fixture, local `qwen3.5:9b` in both model slots produced
7/7 correct answerable fields in reasoning mode, with all eight required
abstentions. Baseline semantic and deterministic modes each answered 1/7.
This is one synthetic run, not a platform benchmark. On the authorized Flix
dry run, both modes proposed the same five direct fields and left seven manual:
the contextual prompts lacked a strong DOM association. No live fill was run.

The evaluation now offers opt-in, synthetic-only per-question diagnostics.
Inspect proposal omissions, schema errors, field-ID mismatches and local proof
rejections before changing the prompt or broadening accepted predicates.
In an earlier live verbose comparison, both `gpt-oss:20b` and `qwen3.5:9b`
selected `abstain/none` on residence, contract, salary and availability (2/7,
direct mappings only), failing to reproduce Qwen's earlier 7/7.

### Root-cause investigation and stabilization checkpoint

Controlled ablations on synthetic profiles isolated four interacting defects
behind the `gpt-oss:20b` 2/7 failure and `qwen3.5:9b` 2/7–7/7 variance:

1. **Question-corrupting redaction:** `_payload()` redacted every non-`None`
   string/number in `Candidate` from page labels and options, replacing question
   terms such as `Poland`, `Employment contract`, `PLN`, `gross`, `month` and
   `Python` with `[redacted]`.
2. **Schema-opaque prompt:** Ollama's `format` JSON schema constrains decoding
   without rendering enum definitions into model prompts. `REASONING_SYSTEM`
   used slash prose (`residence/country`) and omitted `draft` evidence families
   (`programming_languages`, `skills`, `experience`), causing `gpt-oss:20b` to
   plan invalid operations (`set`) or abstain before GBNF coerced the batch.
3. **Random hex field IDs:** Per-snapshot `uuid4().hex[:12]` prefixes perturbed
   greedy decoding on degraded inputs (flipping `qwen3.5:9b` between 7/7,
   8× `draft/professional_interests` and 9× `abstain/none` across prefixes) and
   inflated output tokens.
4. **Static `reasoning=False`:** `gpt-oss:20b` supports only `low`/`medium`/`high`
   thinking levels, whereas `qwen3.5:9b` supports `false`/`true` (and loops
   past 4096 tokens if `think=True` is combined with `temperature=0`).

**Implementation decisions (checkpoint):**
- Narrowed `_payload()` redaction to personal identifiers and private FAQ/CV
  strings (`first_name`, `last_name`, `email`, `phone`, `linkedin`, `github`,
  `cv.path`/basename, FAQ keys/string answers, plus email/URL regexes).
- Made `REASONING_SYSTEM` explicitly list every allowed `(operation, evidence_key)`
  pair and instruct one proposal per input field ID.
- Derived the Ollama `reasoning` (`think`) setting from `/api/show` metadata
  (`False` when supported, `"low"` when only leveled thinking is supported,
  `None` for non-thinking models).
- Replaced random hex snapshot prefixes in `extractor.py` with short monotonic
  snapshot IDs (`s1:1`, `s2:1`, …) while preserving cross-snapshot invalidation.
- Preserved LangGraph (`classify → interpret → validate`), the existing
  `ReasoningProposal` schema, and all security/origin/proof constraints.

**Benchmark and verification results:**
- Release checks: **133 tests passed**, `ruff check` and `ruff format --check`
  passed.
- Live loopback benchmark (`tools/evaluate.py --live --verbose`, 5 consecutive
  runs per model on the 15-control synthetic fixture):
  - `qwen3.5:9b`: **5/5 runs** at **7/7** answerable (`coverage=1.00`),
    **8/8** abstentions (`1.00`), **0** policy violations, `draft` validated as
    `review_only_draft`, `provider_failure=False`, `4.94–5.15s`.
  - `gpt-oss:20b`: **5/5 runs** at **7/7** answerable (`coverage=1.00`),
    **8/8** abstentions (`1.00`), **0** policy violations, `draft` validated as
    `review_only_draft`, `provider_failure=False`, `13.78–19.02s`.

**Known limitations:**
- Cold-loading `gpt-oss:20b` (`13 GB` on 12 GB VRAM) with `keep_alive=0` when
  `JOB_AGENT_REASONING_MODEL != JOB_AGENT_OLLAMA_MODEL` reached `19.02s` on
  run 1—close to the `20s` `REQUEST_SECONDS` budget.
- `derive()` proves only its closed English/Polish regex templates; natural
  bilingual paraphrases remain manual even when the LLM classifies them
  correctly.
- Splitting `operation` and `evidence_key` still allows bucket mismatches on
  unseen topics (e.g., `skills` vs `programming_languages` vs `experience`)
  because the model does not see candidate profile contents.
- `tools/evaluate.py` scores `draft` only on untouched DOM (`None`) in top-line
  metrics rather than reporting draft-validity separately, and baseline
  `validate()` omits `format_faq_boolean=True` (contributing +1/7 to reasoning
  mode on the sponsorship select control).
- Benchmarks are synthetic loopback only; live filling is not verified on any
  recruitment platform.

**Remaining development tasks:**
- Expand the bilingual proof corpus using redacted, explicitly associated
  Polish and English questions (including qualified salary variants), keeping
  weak structural labels out of inference.
- Evaluate collapsing `operation` + `evidence_key` into a single closed intent
  enum so Python resolves `skills`/`programming_languages`/`experience` locally,
  and consider running deterministic `derive()` checks before invoking Ollama.
- Track draft validity explicitly in `tools/evaluate.py` and align boolean FAQ
  formatting between baseline and reasoning modes where appropriate.
- Dry-run an authorized posting with a dynamically mounted application in a
  distinct-origin frame and verify refusals on a local two-origin fixture. Do
  not enable live filling based on dry-run coverage alone.

## Agent execution rules

1. Inspect existing implementation and user changes before starting a package.
2. Implement the earliest incomplete package; do not start all six in parallel.
3. Use its acceptance criteria as the test checklist. Run focused tests and Ruff
   for that package; use the full release gate at P6.
4. Ask before changing product scope or security policy. Use existing conventions
   for ordinary implementation choices; do not ask the user to design internals.
5. Never leave placeholder core behavior or claim untested platform support.
6. Do not commit or push unless explicitly requested.
