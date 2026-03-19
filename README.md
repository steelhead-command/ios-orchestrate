# iOS Agent Orchestration for Claude Code

Two versions of an iOS agent orchestration workflow for [Claude Code](https://docs.anthropic.com/en/docs/claude-code). Each dispatches specialized iOS agents (researcher, architect, implementer, tester, reviewer) in a structured pipeline with quality gates.

Pick one version based on your needs:

| | [ios-orchestrate](./ios-orchestrate/) | [sdk-ios-orchestrate](./sdk-ios-orchestrate/) |
|---|---|---|
| **Type** | Slash command | Plugin (command + MCP server) |
| **Install** | Copy 1 file | Copy 1 folder |
| **Dependencies** | None | `uv` (Python package runner) |
| **Score parsing** | Claude interprets reviewer table | Regex + weighted math (deterministic) |
| **PASS/FAIL gate** | Prose instruction | Programmatic threshold check |
| **Memory writes** | Claude formats and appends files | MCP tool with validation |
| **Pipeline tracking** | Manual checklist in prompt | Persistent dispatch log |
| **Checkpoint/resume** | No (restarts from scratch) | Automatic (survives interrupted sessions) |
| **Version bumps** | Claude edits file directly | Programmatic read/write |

## Which should I use?

**Start with `ios-orchestrate`** if you want the simplest setup. It's a single file, no dependencies, and covers the full pipeline. This is the original version.

**Use `sdk-ios-orchestrate`** if you want deterministic bookkeeping -- the MCP server ensures review scores are computed exactly (not hallucinated), memory writes are structured, and interrupted sessions can resume. Requires `uv` but no manual `pip install`.

Both versions dispatch the same agents in the same order. The difference is how bookkeeping (scoring, file writes, state tracking) is handled.

## Prerequisites

Both versions require these Claude Code agent types to be available:

- `ios-api-researcher` -- Apple frameworks, APIs, WWDC sessions
- `github-researcher` -- GitHub issues, Stack Overflow, open-source patterns
- `web-researcher` -- Blogs, tutorials, third-party library docs
- `ios-architect` -- Architecture design, ADRs, module structure
- `ios-implementer` -- Production Swift/SwiftUI code
- `ios-tester` -- XCTest unit tests, XCUITest UI tests
- `ios-reviewer` -- 8-category rubric scoring with PASS/FAIL

Both also reference iOS skill files (`~/.claude/ios-skills/`) for project standards context passed to each agent.

## Installation

See each folder's README for installation instructions:

- [ios-orchestrate/README.md](./ios-orchestrate/README.md)
- [sdk-ios-orchestrate/README.md](./sdk-ios-orchestrate/README.md)

## License

MIT
