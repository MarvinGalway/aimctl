---
aim-role: requirements
project: aim-toolkit
version: 0.1.0
---

# REQUIREMENTS — AIM Toolkit

A command-line toolkit that integrates the Aligned Implementation Method (AIM) with aider and git worktrees, enabling phase-isolated AI-assisted development backed by the DeepSeek API.

---

## 1. Problem Statement

### What is being built

A single command-line tool, `aim`, that orchestrates AIM phase execution across isolated git worktrees. Each phase runs in its own sibling worktree with its own branch. The tool launches aider (configured for DeepSeek) inside the worktree, provides a fresh-context validator for phase completion, and gates merges into the main branch behind validated phase approval.

### What success looks like

A developer following AIM on a DeepSeek-backed aider workflow can:

1. Start a phase in one command, with a clean worktree and aider pre-configured.
2. Run a fresh-context validator that produces a Gap Report or phase approval.
3. Merge a validated phase back to main through a hard-gated command that refuses to merge unvalidated work.
4. Roll back a phase cleanly, discarding its worktree and branch with one command.
5. Track cumulative DeepSeek API costs per phase and across the project.

Every phase becomes a reviewable boundary in git history. Every merge is preceded by a machine-recorded validation decision. No silent drift, no unvalidated code on main.

### Who it serves

A single developer using AIM methodology with aider + DeepSeek. Not a team tool in v1 — no shared state, no concurrent-developer coordination.

---

## 2. Technology Stack

| Layer | Choice | Rationale |
|---|---|---|
| Dispatcher + git-heavy scripts | Bash 5+ | Native git integration, no dependency footprint, portable across Linux and macOS |
| API-calling subcommands | Python 3.10+ | Richer text handling, mature `requests`/`httpx`, readable DeepSeek payload construction |
| Dependency management | `pip install --user` or pipx | Single-user tool, avoid global site-packages pollution |
| Model provider | DeepSeek via aider's LiteLLM integration | Cost efficiency; aider is model-agnostic by design |
| Default model (implementation) | `deepseek/deepseek-chat` | Latency-optimized for edit loops |
| Default model (validation) | `deepseek/deepseek-reasoner` | Reasoning-heavy tasks benefit from the reasoner variant |
| Editor | aider (latest stable) | User's chosen executor; supports `--read`, `--message`, `--yes-always` |
| Version control | Git 2.38+ | `git worktree` features mature and stable |
| Test runner for toolkit self-tests | pytest 8+ | Standard Python choice; matches AIM's test-first cycle |
| Packaging | `setup.cfg` + entry points, single package `aim_toolkit` | Standard Python packaging, installable with one command |

The toolkit will not pin transitive dependencies tightly — DeepSeek API endpoints and aider versions evolve, and the tool needs to tolerate that.

---

## 3. Functional Requirements

### 3.1 Command surface

The toolkit exposes a single dispatcher `aim` with the following subcommands:

- `aim init` — Bootstrap AIM in the current repo: create `.ai-templates/`, generate phase-N.md templates from REQUIREMENTS.md's ACs, commit `AGENT.md` and `INIT.md` if present at known paths.
- `aim phase-start N` — Create worktree for phase N, copy phase-N.md template into `.ai/`, launch aider.
- `aim validate N` — Fresh-context validator: reads requirements + phase state + git diff + test output, calls DeepSeek, emits Gap Report or approval to phase-N.md.
- `aim phase-merge N` — Hard-gated merge of `aim/phase-N` into main.
- `aim phase-rollback N` — Discard worktree and optionally branch for phase N.
- `aim status` — Show active worktrees, validation state per phase, cumulative cost.
- `aim cost` — Report DeepSeek API spend per phase and total.
- `aim --help`, `aim <subcommand> --help` — Usage.

### 3.2 Worktree management

- Worktrees live in a sibling directory named `<repo-name>.aim/` adjacent to the main repository.
- Branch names follow the pattern `aim/phase-N` where N is a positive integer.
- Each worktree is created from the tip of `main` (or configurable base branch) at the moment of `phase-start`.
- Each worktree has its own gitignored `.ai/` directory with a `phase-N.md` file.
- `REQUIREMENTS.md` and `AGENT.md` are accessed from the main repo path via aider's `--read` flag, not copied. Single source of truth.

### 3.3 Phase validation

- `aim validate N` runs in the phase-N worktree.
- Inputs passed to DeepSeek: REQUIREMENTS.md content, phase-N.md content, `git diff main...HEAD` output, and fresh test run stdout/stderr.
- System prompt instructs DeepSeek to act as a strict AIM Validator and emit either:
  - A machine-readable approval marker: `AIM_PHASE_APPROVED: phase-N` followed by a human-readable confirmation block.
  - A Gap Report in the exact format specified by AGENT.md.
- Validator output is appended to phase-N.md under a timestamped section, never overwriting previous validation attempts (audit trail).
- Validator exits 0 on approval, non-zero on gaps found, with a distinct exit code for API failures vs gap-found results.

### 3.4 Merge gate

- `aim phase-merge N` refuses to proceed unless:
  1. The phase-N worktree exists and is clean (no uncommitted changes).
  2. The most recent validation result in phase-N.md contains `AIM_PHASE_APPROVED: phase-N`.
  3. The current test suite passes inside the phase-N worktree.
  4. Merging into main does not produce conflicts.
- On approval, performs `git merge --no-ff aim/phase-N` into main, runs main's test suite, and only on success removes the worktree.
- On any gate failure, exits with a non-zero code and a message pointing at the specific failed check. No `--force` flag in v1. Hard block means hard block.

### 3.5 Template generation

- `aim init` generates `.ai-templates/phase-N.md` files for each phase identified in REQUIREMENTS.md.
- Template generation calls DeepSeek with REQUIREMENTS.md as input, asking the model to decompose ACs into phases per AIM's Stepwise Refinement rules.
- Templates are committed to the repo on the main branch. Per-phase working state (`.ai/phase-N.md` inside a worktree) is gitignored.
- `aim phase-start N` copies the template into the new worktree's `.ai/` directory.

### 3.6 Rollback

- `aim phase-rollback N` removes the phase-N worktree via `git worktree remove --force`.
- By default, the branch `aim/phase-N` is preserved (audit trail). A `--delete-branch` flag removes it.
- Never touches main.

### 3.7 Gap-report audit trail

- Every invocation of `aim validate N` appends to phase-N.md under a new timestamped header.
- Previous validation attempts are never edited or deleted.
- `aim status` can display the chronological sequence of validation outcomes for any phase.

### 3.8 Cost tracking

- Every DeepSeek API call made by the toolkit logs to `.ai/costs.jsonl` on the main worktree (or wherever TODO.md lives).
- Each log entry records: timestamp, phase, subcommand, model, input tokens, output tokens, computed USD cost using current DeepSeek pricing from a config file.
- `aim cost` aggregates and displays per-phase and total spend.
- aider's own DeepSeek costs are NOT tracked by the toolkit — aider manages its own session costs. This limitation is documented, not hidden.

---

## 4. Non-Functional Requirements

### 4.1 Performance

- `aim phase-start N` must complete in under 5 seconds on a repo of <1GB, excluding aider's own startup.
- `aim validate N` is bounded by DeepSeek API latency; the toolkit itself adds no more than 2 seconds of overhead on top of the API round trip.
- `aim status` must complete in under 1 second regardless of phase count.

### 4.2 Reliability

- All state-mutating operations (worktree creation, merge, rollback) are idempotent where possible and fail cleanly where not. A failed `phase-start` must not leave a partial worktree behind.
- API failures in `aim validate` must surface clearly and not corrupt phase-N.md. Append-only writes protect the audit trail.
- Git errors propagate with useful context, not just exit code numbers.

### 4.3 Security

- The DeepSeek API key is read from the `DEEPSEEK_API_KEY` environment variable. Never stored in repo files, never logged.
- If the key is missing, subcommands that need it fail early with a clear message. Git-only subcommands (`phase-start`, `phase-merge`, `phase-rollback`, `status`) work without the key.
- Never shell out with user-supplied input interpolated unquoted. All git commands use explicit argument arrays.

### 4.4 Portability

- Supported on Linux and macOS.
- Windows support is out of scope for v1.
- All scripts tolerate the absence of optional tools (e.g. `jq`) by falling back gracefully or failing with actionable messages.

### 4.5 Observability

- Per AIM's own Observability Layer principles, the toolkit emits structured log output to stderr on every subcommand, tagged with a correlation ID per invocation.
- The `X-Agent-Debug: true` header pattern applies to the DeepSeek API calls — when set, the toolkit logs full request/response payloads (minus the API key) to `.ai/debug/<correlation-id>.log`.
- Cost tracking data itself serves as observability of API usage.

### 4.6 Usability

- Every subcommand's `--help` output shows usage, exit codes, and one concrete example.
- Error messages state what went wrong AND what to do next.
- `aim status` is the first command a new user should run to understand state; its output must be legible without additional explanation.

---

## 5. Integrations

| Integration | Purpose | Interface |
|---|---|---|
| Git | Worktree creation/removal, branch management, merge, diff | `git` CLI, subprocess calls with explicit argument arrays |
| Aider | Phase implementation and refinement | Subprocess invocation with `--model`, `--read`, `--message`, working directory set to worktree path |
| DeepSeek API | Template generation and phase validation | HTTPS POST to `api.deepseek.com/chat/completions`, authenticated via `DEEPSEEK_API_KEY` env var |
| Test runner (pytest default, configurable) | Validation gates and merge gates | Subprocess invocation, output captured to files under `.ai/logs/` |
| Project's own AIM protocol | Source of truth for methodology | AGENT.md loaded as aider's read-only context; REQUIREMENTS.md loaded as read-only context |

No integrations with external services beyond DeepSeek. No telemetry. No cloud state.

---

## 6. Edge Cases and Boundaries

### 6.1 Invalid or missing inputs

- `aim phase-start N` where N is not a positive integer: error, list valid phase numbers from templates.
- `aim phase-start N` where phase-N template doesn't exist: error, suggest `aim init`.
- `aim phase-start N` where the worktree already exists: error, suggest `aim phase-rollback N` first.
- `aim validate N` where the phase-N worktree doesn't exist: error, suggest `aim phase-start N`.
- `aim phase-merge N` with uncommitted changes in the worktree: error, show `git status` output.
- `aim phase-merge N` with unresolved gaps in phase-N.md: error, print most recent Gap Report.
- Any subcommand run outside a git repository: error, pointing to `aim init` or manual setup.

### 6.2 Concurrent invocations

- Running two `aim validate N` calls simultaneously for the same N: behavior is "last write wins" on phase-N.md, which is acceptable because both writes are append-only timestamped blocks. Documented, not prevented.
- Running `aim phase-merge N` while aider is still active in the worktree: detected via worktree lockfile or git's own concurrency handling; fail with a clear message.

### 6.3 API and network failures

- DeepSeek API returns 429 (rate limit): retry with exponential backoff, up to 3 attempts, then fail with diagnostic.
- DeepSeek API returns 5xx: single retry after 2 seconds, then fail.
- Network timeout: fail immediately with a clear message, do NOT partially write output.
- Invalid API key (401): fail immediately, point at the env var.

### 6.4 Git-state failures

- Main branch has diverged from the worktree's base: `aim phase-merge` detects this and refuses to merge, suggesting a rebase flow (not automated in v1).
- Worktree directory was manually deleted without `git worktree remove`: `aim status` detects orphaned metadata and offers `aim phase-rollback --cleanup` to clean it.
- Branch exists but worktree does not: same as above.

### 6.5 Template generation edge cases

- REQUIREMENTS.md exists but has no clear AC structure: DeepSeek is instructed to flag this and the toolkit exits with a message asking the user to strengthen requirements first.
- DeepSeek generates phase templates referring to files/entities not present in the repo: accepted silently — these are planning artifacts; the user reviews them before committing.

### 6.6 Cost tracking edge cases

- DeepSeek pricing config file missing or malformed: cost tracking degrades to token-count-only (no USD estimate), toolkit keeps working.
- `.ai/costs.jsonl` file is corrupt or unreadable: `aim cost` prints a warning and the per-phase breakdown it can recover.

### 6.7 Validation re-entry

- If a Gap Report is produced, and the user fixes and re-validates, the new validation appends to phase-N.md. AIM's re-entry rule applies: re-run affected tests before re-validating. The toolkit does not enforce this automatically — that's the developer's discipline per AGENT.md.

---

## 7. Out of Scope for v1

Explicit non-goals to prevent scope creep:

- Multi-developer/team support (shared state, locking, PR integration).
- CI/CD integration (GitHub Actions, pre-commit hooks).
- Web UI or TUI beyond CLI output.
- Support for models other than DeepSeek at the validator layer (aider handles its own model choice).
- Windows support.
- Automatic rebase or conflict resolution during merge.
- A `--force` flag on any destructive operation.
- Support for nested worktrees or non-linear phase graphs (phase 3a, phase 3b). Phases are a linear sequence in v1.

---

## 8. Glossary

| Term | Definition |
|---|---|
| Phase | A vertical slice of AIM implementation, numbered sequentially, executed in an isolated worktree |
| Worktree | A git worktree linked to the main repository, living in the sibling `<repo>.aim/` directory |
| Main | The target branch for merged, validated phases. Default `main`, configurable |
| Gap Report | The structured output AIM's Validation step produces when implementation doesn't match ACs |
| AIM_PHASE_APPROVED | A machine-readable marker emitted by `aim validate` when a phase passes validation |
| Fresh-context validation | A DeepSeek API call made without any carry-over conversation history from the implementation agent |
