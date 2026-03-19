# ios-orchestrate (Slash Command)

A Claude Code slash command that orchestrates specialized iOS agents through a structured pipeline: research, architecture, implementation, testing, and review with quality gates.

## Installation

Copy the workflow command file to your Claude Code commands directory:

```bash
mkdir -p ~/.claude/commands/workflows
cp ios-orchestrate.md ~/.claude/commands/workflows/ios-orchestrate.md
```

## Usage

In Claude Code:

```
/workflows:ios-orchestrate build a settings screen with profile editing
/workflows:ios-orchestrate --bugfix fix the crash in UserProfileViewModel
/workflows:ios-orchestrate --refactor modernize the NetworkService to async/await
/workflows:ios-orchestrate --app build a weather tracking app
```

## Workflow Types

| Flag | Keywords | Pipeline |
|------|----------|----------|
| `--feature` (default) | "build", "create", "add", "implement" | Research -> Architecture -> Implement -> Test -> Review -> Ship |
| `--bugfix` | "fix", "bug", "crash", "broken" | Research -> Root Cause -> Fix -> Regression Tests -> Review -> Ship |
| `--refactor` | "refactor", "clean up", "modernize" | Baseline Review -> Plan -> Refactor -> Verify Tests -> Comparison Review -> Ship |
| `--app` | "build an app", "new app" | Same as feature but loops implementer per screen |

## Pipeline Phases

1. **Research** -- 3 agents in parallel (ios-api-researcher, github-researcher, web-researcher), plus up to 3 domain agents
2. **Architecture** -- ios-architect produces ADRs, module diagrams, protocol definitions
3. **Implementation** -- ios-implementer writes production Swift/SwiftUI code
4. **Testing** -- ios-tester writes unit and UI tests
5. **Review** -- ios-reviewer scores against 8-category rubric (must score >= 4.0/5 to pass, up to 3 retry iterations)
6. **Ship** -- Captures design decisions, bumps version, writes session memory

User confirmation is requested between research, architecture, and implementation phases.

## Requirements

- Claude Code with the iOS agent types listed in the [parent README](../README.md#prerequisites)
- iOS skill files in `~/.claude/ios-skills/` (referenced for project standards)
