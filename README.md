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

## Read-only form inspection

On NixOS, use system Chromium or run `nix shell nixpkgs#chromium` and set
`JOB_AGENT_BROWSER_EXECUTABLE="$(command -v chromium)"` in that shell. On
supported non-NixOS platforms, `uv run playwright install chromium` installs
the default browser. A graphical session is required.

```sh
uv run job-agent "https://example.com/apply" --dry-run
```

Dry-run opens the URL in Chromium, reports recognized Polish and English field
names and proposed profile keys, then closes the inspection browser. It does not
change form values, open custom widgets, upload files or submit the application.
Opening the URL itself still makes network requests. Form filling is not yet
available.
