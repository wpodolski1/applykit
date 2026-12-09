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
| `JOB_AGENT_OLLAMA_URL` | Ollama endpoint, default `http://127.0.0.1:11434`. |
| `JOB_AGENT_OLLAMA_MODEL` | Model name, default `qwen2.5:7b`. |
| `JOB_AGENT_ALLOW_REMOTE_OLLAMA` | Set to `1` only to explicitly allow a non-loopback endpoint. |

For semantic matching, install Ollama, start `ollama serve` if needed and run
`ollama pull qwen2.5:7b` (or pull the configured model). Only eligible fields
without an exact bilingual match are sent to Ollama. The request contains
bounded field metadata and schema keys, not candidate answers or CV content.
Provider errors leave those fields unresolved; exact matches still work.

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
No specific third-party recruitment platform has been verified.
