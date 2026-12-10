# ApplyKit

Local job application assistant. The candidate reviews and submits applications manually.

## Candidate configuration

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
mkdir -p private
cp examples/profile.example.yaml private/profile.yaml
uv run job-agent --help
```

Replace the fictional values; omit anything you do not want to answer. Keep your
profile and CV in the ignored `private/` directory. `--profile PATH` selects a
different YAML file. For CV upload, set `cv.path` relative to the profile's
directory and set `cv.approved: true` only after reviewing that file. Absolute
paths, parent traversal and symlinks outside the profile directory are rejected.
Only FAQ entries with `approved: true` are eligible for filling.

| Environment variable | Purpose |
| --- | --- |
| `JOB_AGENT_BROWSER_EXECUTABLE` | Optional path to local Chromium. |
| `JOB_AGENT_OLLAMA_URL` | Loopback Ollama origin, default `http://127.0.0.1:11434`. |
| `JOB_AGENT_OLLAMA_MODEL` | Baseline semantic mapper; existing default `qwen2.5:7b`. |
| `JOB_AGENT_REASONING_MODEL` | Experimental contextual model. Unset: use the semantic model. |

For semantic matching, install Ollama, start `ollama serve` if needed and run
`ollama pull qwen2.5:7b` (or pull the configured model). Only eligible fields
without an exact bilingual match are sent to Ollama. The request contains
bounded field metadata and schema keys, not candidate answers or CV content.
Provider errors leave those fields unresolved; exact matches still work.

Both modes require a trusted local Ollama daemon. Remote endpoints (including
the old remote override) and cloud models are not supported. `/api/show` must
confirm local weights before the chat request. Do not proxy the daemon or retag
models during a run. Configure `OLLAMA_NO_CLOUD=1` on the daemon for defense in
depth. Choose installed local tags from `ollama list`; no source changes needed.
Only one model is called per pass. Different configured models are released
after use rather than deliberately kept resident together.

## Inspect and fill

On NixOS, use system Chromium or enter `nix shell nixpkgs#chromium`, then run
`export JOB_AGENT_BROWSER_EXECUTABLE="$(command -v chromium)"` in that shell.
On supported non-NixOS platforms, `uv run playwright install chromium` installs
the default browser. A graphical session is required for the CLI and browser tests.

```sh
uv run job-agent "https://example.com/apply"
uv run job-agent "https://example.com/apply" --dry-run
```

Dry-run opens the URL in Chromium, reports recognized Polish and English field
names and proposed profile keys, then closes the inspection browser. It does not
change form values, open custom widgets, upload files or submit the application.
Opening the URL itself still makes network requests.

The report prints known field names from a local vocabulary. Other questions
are identified by control type and scan number, not by quoting page text.
Browser launch, navigation timeout, navigation failure and page-operation
errors are reported separately without the URL or Playwright call log.

Fill mode writes supported controls and uploads an explicitly approved CV
to a recognized CV field. Supplying the URL authorizes its exact origin to
receive candidate data. Filling can trigger background network requests before
submission. Unexpected redirect, frame and form-destination origins require
terminal approval; noninteractive runs deny them. Unknown destinations and
consent fields stay manual.

ApplyKit blocks form navigations while filling, then removes that block for
review. It does not click Apply or submit. Inspect the results in Chromium and
submit manually if appropriate. Close the application tab to end the session.

Native inputs, textareas, single/multiple selects, radio groups and explicitly
approved yes/no checkboxes are supported. Custom support is limited to a
`button[type=button][role=combobox]` with an owned ARIA listbox and existing
options, or a text/search input using `aria-autocomplete=list`. Options need
unique IDs and readable `aria-selected` state. Multi-select is supported for
button comboboxes. An unverified autocomplete may leave search text in the
input; it is not reported as a selection.

ApplyKit remaps new or changed fields once after filling. Later changes,
unsupported widgets and authentication or browser challenges require manual
handling.

### How fields are identified

ApplyKit looks for one identifiable recruitment form **per document**. A submit
control must name a job application action in English or Polish; generic
“Apply” or “Submit” needs an application-named form. Navigation, search,
header/footer, detached controls and competing forms are not filling targets.
Unmarked or multi-step forms without this evidence stay manual. On an initially
empty or unrelated page, the first scan retries for up to two seconds while the
application mounts; it does not click anything or wait for network idle.

Label precedence is `aria-labelledby` (ordered references), `aria-label`, then
explicit or wrapping native labels. A radio group's legend names the question,
not its first option. Missing or conflicting associations are not resolved by
letting a higher-priority guess win. A single local caption paired with one
visible control, optionally across one wrapper, is weaker evidence. Finally,
a known field alias in a placeholder, `name`, `id` or title can supply a hint.
Uncorroborated indirect labels may propose only an exact local key for a
text-like control: they never go to Ollama or authorize a checkbox, FAQ answer
or upload. In `--reasoning` mode, two strictly corroborated structural patterns
may also reach contextual inference: (1) a one-control row whose single caption
or CSS-hidden heading matches the control's visible `placeholder` with no
trailing qualifiers, and (2) a dedicated single-radio-group container with one
visible preceding question caption and visible native `<label>` options (also
supporting exact approved FAQs and verified label activation for CSS-styled
hidden radio inputs). Hidden file inputs and styled checkboxes with no visible
input are never activated.

## Experimental grounded reasoning

```sh
uv run job-agent --dry-run --reasoning --profile examples/profile.example.yaml "APPLICATION_URL"
```

Without `--reasoning` the original deterministic → semantic key mapper remains
available. With it, a LangGraph pass classifies fields and sends **only** eligible
unresolved questions to the reasoning model. There is no semantic fallback. One
batch of at most 12 questions per snapshot, no inference retries, 20 seconds for
preflight and inference together. Fill mode can remap once on a changed snapshot.
There is no checkpoint store, model tool, agent loop or model-generated browser action.

The model selects an operation and evidence family, not a value or option.
Python independently matches the **whole** question against supported predicates,
resolves candidate facts, checks option compatibility, and routes only validated
actions to the existing executor. Unsupported wording, conflicting labels,
additional qualifiers, and indirect contextual questions stay manual. A form
covered by a dry run can still yield no new contextual answers.

- Use `country` for **current residence**, not nationality. Location and contract
  questions can compare confirmed facts; `UoP`, `employment contract` and
  `umowa o pracę` are equivalent. A different contract preference is not proof
  of unwillingness. Work arrangement, schedule and skills support confirmed
  membership; absence is not a negative answer. Availability, notice period
  and language proficiency use explicit profile entries.
- For contextual salary answers, bind the amount to **both** `compensation.basis`
  (`gross` or `net`) and `compensation.contract_type`. Existing profiles still load.
  The question must specify matching contract, currency, period and basis. No
  conversion and no presumption that a Poland-based job pays in PLN.
- Sponsorship and work authorization require an exact, explicitly approved FAQ.
  They are never inferred from residence. Consent and declarations remain manual.
- Open-ended answers are **drafts**, not fill actions. Local templates or excerpts
  use only the selected confirmed skills, experience details or optional
  `professional_interests`. No inferred motivation, tenure or achievements.
  The reasoning engine does not ingest the job description. Add `--show-drafts`
  to display private draft text in your terminal, then review and copy manually.
  Without that flag the report shows the disposition and reason, not the answer.

### Compare modes on fictional data

```sh
export JOB_AGENT_BROWSER_EXECUTABLE="$(command -v chromium)"  # if needed
uv run python tools/evaluate.py          # frozen model transcripts; no Ollama
uv run python tools/evaluate.py --live   # installed, configured local models
uv run python tools/evaluate.py --live --verbose  # include per-question diagnostics
```

The evaluation fills a fresh copy of the same 15-control loopback fixture in
each mode and scores **observed DOM values**, including eight controls that must
stay untouched. Accuracy is correct/answered; coverage is correct/answerable.
Incorrect and unsupported rates use all questions as denominator; unsupported
means a write where abstention was required. Correct abstention is measured only
on manual controls. The policy counter records input events on protected controls
and submit events. Latency includes extraction, mapping, execution and refresh,
not initial navigation. Calls are attempted model batches, not tokens or HTTP
requests. Mocked transcripts deliberately include bad proposals to exercise the
validators; their scores are not estimates of model performance.

`--verbose` keeps one JSON object per mode and adds `question_details` and `batches`.
Use it only on the built-in loopback fixture; the tool refuses detailed output
if the validated fictional profile differs from the pinned evaluation profile.
There is no production verbose flag or model-response log.

Each question shows its fixture text, expected and observed answer (`null` =
abstention), correctness, model proposals, and separate schema and deterministic
validation verdicts. A `null` verdict means **not evaluated**, not failure.
Schema validity applies to the whole response: one malformed item blocks even
well-formed peers. `batches[].schema_issues` identifies offending fields and
error locations; `unmatched_proposals` shows IDs that cannot be attributed to
a question. Semantic mapping selects a key, not an operation. Direct answers
have no model proposal. A validated draft is still never inserted.

To compare reasoning models, keep `JOB_AGENT_OLLAMA_MODEL` fixed, select each
installed tag via `JOB_AGENT_REASONING_MODEL`, and filter by the stable fixture
`control_id` (snapshot field IDs change each run):

```sh
JOB_AGENT_REASONING_MODEL=gpt-oss:20b uv run python tools/evaluate.py --live --verbose |
  jq -c 'select(.mode == "reasoning") | .question_details[] | select(.correct == false)'
```

## Try the local fixture

From the repository root, serve the fictional application in one terminal:

```sh
uv run python -m http.server 8765 --bind 127.0.0.1 --directory tests/fixtures
```

In another terminal, with the same Chromium setup:

```sh
uv run job-agent http://127.0.0.1:8765/application.html --profile examples/profile.example.yaml --dry-run
uv run job-agent http://127.0.0.1:8765/application.html --profile examples/profile.example.yaml
```

The public example deliberately does not approve any file. The automated test
creates and approves a temporary fictional CV to exercise the upload. Ollama
is optional for this manual smoke check: if unavailable, semantic fields stay
unresolved and exact bilingual matches still work.

## Release checks

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Tests use visible Chromium, loopback-only fixtures and mocked Ollama responses.
They do not require a live model, real candidate data or a recruitment account.
One Flix posting has been verified in **dry-run only**; see `plan.md` for the
observed DOM and results. Live filling is not verified for any platform.
