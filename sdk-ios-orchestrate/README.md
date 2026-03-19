# sdk-ios-orchestrate (Plugin with MCP Server)

A Claude Code plugin that enhances the iOS orchestration pipeline with deterministic MCP-powered bookkeeping. A Python MCP server handles review score parsing, memory writes, pipeline tracking, checkpoint/resume, and version management.

## Installation

### Prerequisites

Install `uv` (the MCP server uses it to auto-provision Python and dependencies):

```bash
brew install uv
```

### Install the plugin

Copy this entire folder to your Claude Code plugins directory:

```bash
cp -r sdk-ios-orchestrate ~/.claude/plugins/sdk-ios-orchestrate
```

Claude Code auto-discovers plugins from `~/.claude/plugins/`. No further configuration needed -- `uv` handles Python version and dependency installation on first run.

## Usage

In Claude Code:

```
/sdk-ios-orchestrate build a settings screen with profile editing
/sdk-ios-orchestrate --bugfix fix the crash in UserProfileViewModel
/sdk-ios-orchestrate --refactor modernize the NetworkService to async/await
```

## What the MCP Server Does

The MCP server (`mcp-server/server.py`) provides 11 tools that make pipeline operations deterministic:

### Review & Quality Gate
- `parse_review_score` -- Regex-based score extraction with weighted-average math (no hallucinated scores)

### Memory & Persistence
- `write_design_taste` -- Parses DESIGN_DECISIONS blocks and appends to design-taste.md
- `write_session_memory` -- Appends session entries to orchestrator-memory.md with 5-entry cap and automatic archival

### Pipeline Tracking
- `track_agent_dispatch` -- Logs agent dispatches with phase and status
- `get_pipeline_status` -- Returns completed/pending phases and dispatched agents

### Checkpoint/Resume
- `save_checkpoint` -- Serializes pipeline state after each phase
- `load_checkpoint` -- Restores state for resuming interrupted pipelines
- `clear_checkpoint` -- Cleans up state file after successful Ship

### Workflow Detection
- `detect_workflow_type` -- Classifies tasks as feature/bugfix/refactor/app

### Project Management
- `get_project_version` -- Extracts version and build from .xcconfig or Info.plist
- `bump_version` -- Programmatic version/build number increments

## Checkpoint/Resume

If a session is interrupted mid-pipeline:

1. Next run calls `load_checkpoint`
2. Completed phases are skipped, their outputs restored
3. Pipeline resumes from the next incomplete phase
4. After successful Ship, `clear_checkpoint` removes the state file

Pipeline state is stored in `mcp-server/pipeline_state.json` (auto-created, not committed).

## Requirements

- `uv` (install via `brew install uv`)
- Claude Code with the iOS agent types listed in the [parent README](../README.md#prerequisites)
- iOS skill files in `~/.claude/ios-skills/` (referenced for project standards)
