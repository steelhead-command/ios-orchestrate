# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp"]
# ///
"""
iOS Orchestrator MCP Server

Provides deterministic bookkeeping tools for the sdk-ios-orchestrate workflow:
- Review score parsing and PASS/FAIL gating
- Design taste and session memory writes
- Pipeline tracking and checkpoint/resume
- Workflow detection and version management
"""

import json
import os
import re
from datetime import datetime
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PLUGIN_DIR = Path(__file__).resolve().parent.parent
STATE_FILE = Path(__file__).resolve().parent / "pipeline_state.json"
IOS_SKILLS_DIR = Path.home() / ".claude" / "ios-skills"
DESIGN_TASTE_FILE = IOS_SKILLS_DIR / "design-taste.md"
ORCHESTRATOR_MEMORY_FILE = IOS_SKILLS_DIR / "orchestrator-memory.md"

# Reviewer rubric weights (from ios-reviewer.md)
CATEGORY_WEIGHTS = {
    "Swift Conventions": 1.0,
    "HIG Compliance": 1.0,
    "Accessibility": 1.5,
    "Performance": 1.0,
    "Memory Safety": 1.5,
    "Error Handling": 1.0,
    "Testability": 1.0,
    "Documentation": 0.5,
}
TOTAL_WEIGHT = sum(CATEGORY_WEIGHTS.values())  # 8.5
PASS_THRESHOLD = 4.0

# Workflow detection keywords
WORKFLOW_KEYWORDS = {
    "app": ["build an app", "new app", "create an app", "full app"],
    "bugfix": ["fix", "bug", "crash", "broken", "not working", "regression"],
    "refactor": ["refactor", "clean up", "improve", "modernize", "migrate", "tech debt"],
    "feature": ["build", "create", "add", "implement", "new feature", "new screen"],
}
WORKFLOW_FLAGS = {
    "--app": "app",
    "--bugfix": "bugfix",
    "--refactor": "refactor",
    "--feature": "feature",
}

# Version bump rules per workflow type
VERSION_BUMP_MAP = {
    "feature": "minor",
    "bugfix": "patch",
    "app": "major",
    "refactor": "build",
}

# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

mcp = FastMCP("ios-orchestrator")

# In-memory dispatch log (also persisted in pipeline_state.json)
_dispatch_log: list[dict] = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_state() -> dict:
    """Load pipeline state from disk."""
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def _save_state(state: dict) -> None:
    """Persist pipeline state to disk."""
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


# ---------------------------------------------------------------------------
# 1. parse_review_score
# ---------------------------------------------------------------------------


@mcp.tool()
def parse_review_score(reviewer_output: str) -> dict:
    """Parse ios-reviewer output to extract scores and compute PASS/FAIL.

    Extracts per-category scores from the rubric scorecard table,
    computes the weighted average using the official weights
    (Swift 1x, HIG 1x, Accessibility 1.5x, Performance 1x,
    Memory Safety 1.5x, Error Handling 1x, Testability 1x, Documentation 0.5x),
    and returns a definitive PASS/FAIL based on the 4.0/5 threshold.

    Args:
        reviewer_output: The full text output from the ios-reviewer agent.

    Returns:
        Dict with score, passed, categories, verdict, and raw_weighted_sum.
    """
    categories: dict[str, float] = {}

    # Try to parse the scorecard table rows
    # Pattern: | Category Name | X/5 | ... |
    for name, weight in CATEGORY_WEIGHTS.items():
        # Match e.g. "| Swift Conventions | 4/5 |" or "| Swift Conventions | 4.5/5 |"
        pattern = re.compile(
            rf"\|\s*{re.escape(name)}\s*\|\s*(\d+(?:\.\d+)?)\s*/\s*5\s*\|",
            re.IGNORECASE,
        )
        match = pattern.search(reviewer_output)
        if match:
            categories[name] = float(match.group(1))

    # If table parsing got nothing, try line-based pattern:
    # "Swift Conventions: 4/5" or "Swift Conventions — 4.5/5"
    if not categories:
        for name in CATEGORY_WEIGHTS:
            pattern = re.compile(
                rf"{re.escape(name)}\s*[:\u2014\-]+\s*(\d+(?:\.\d+)?)\s*/\s*5",
                re.IGNORECASE,
            )
            match = pattern.search(reviewer_output)
            if match:
                categories[name] = float(match.group(1))

    # Compute weighted average
    if categories:
        weighted_sum = sum(
            categories[cat] * CATEGORY_WEIGHTS[cat]
            for cat in categories
            if cat in CATEGORY_WEIGHTS
        )
        score = round(weighted_sum / TOTAL_WEIGHT, 2)
    else:
        # Fallback: try to extract overall score directly
        # Match "Avg: 4.2/5" or "**Avg: 4.2/5**" or "Weighted Average: 4.2/5"
        avg_match = re.search(
            r"(?:Avg|Average|Overall|Total)[:\s]*\**(\d+(?:\.\d+)?)\s*/\s*5",
            reviewer_output,
            re.IGNORECASE,
        )
        if avg_match:
            score = float(avg_match.group(1))
        else:
            score = 0.0
        weighted_sum = score * TOTAL_WEIGHT

    passed = score >= PASS_THRESHOLD

    # Extract verdict if present
    verdict_match = re.search(r"Verdict:\s*(PASS|FAIL)", reviewer_output, re.IGNORECASE)
    verdict = verdict_match.group(1).upper() if verdict_match else ("PASS" if passed else "FAIL")

    return {
        "score": score,
        "passed": passed,
        "categories": categories,
        "verdict": verdict,
        "raw_weighted_sum": round(weighted_sum, 2),
        "total_weight": TOTAL_WEIGHT,
        "categories_parsed": len(categories),
    }


# ---------------------------------------------------------------------------
# 2. write_design_taste
# ---------------------------------------------------------------------------


@mcp.tool()
def write_design_taste(
    design_decisions_text: str, feature_name: str, date: str
) -> dict:
    """Parse a DESIGN_DECISIONS block and append entries to design-taste.md.

    Each decision is formatted as:
    [date] [feature-name] [category]: [specific decision with values]

    Args:
        design_decisions_text: The raw DESIGN_DECISIONS block from ios-implementer.
        feature_name: Short kebab-case name for the feature (e.g. "radar-overlay").
        date: Date string in YYYY-MM-DD format.

    Returns:
        Dict with entries_added count and the formatted entries.
    """
    # Parse decisions: look for lines with [category]: description
    # or lines with category — description, or CATEGORY: description
    entries = []
    for line in design_decisions_text.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("```"):
            continue

        # Try [category]: description
        match = re.match(r"\[([^\]]+)\]\s*:\s*(.+)", line)
        if match:
            category = match.group(1).strip().lower()
            decision = match.group(2).strip()
            entries.append(f"[{date}] [{feature_name}] [{category}]: {decision}")
            continue

        # Try "- **category**: description" (markdown bold)
        match = re.match(r"-?\s*\*\*([^*]+)\*\*\s*:\s*(.+)", line)
        if match:
            category = match.group(1).strip().lower()
            decision = match.group(2).strip()
            entries.append(f"[{date}] [{feature_name}] [{category}]: {decision}")
            continue

        # Try "category: description" (plain)
        match = re.match(r"([a-zA-Z][a-zA-Z\s\-]+)\s*:\s*(.+)", line)
        if match:
            category = match.group(1).strip().lower()
            decision = match.group(2).strip()
            entries.append(f"[{date}] [{feature_name}] [{category}]: {decision}")
            continue

    if entries:
        if not DESIGN_TASTE_FILE.exists():
            DESIGN_TASTE_FILE.parent.mkdir(parents=True, exist_ok=True)
            DESIGN_TASTE_FILE.write_text("# Design Taste Memory\n\n")
        content = DESIGN_TASTE_FILE.read_text()
        if not content.endswith("\n"):
            content += "\n"
        content += "\n".join(entries) + "\n"
        DESIGN_TASTE_FILE.write_text(content)

    return {
        "entries_added": len(entries),
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# 3. write_session_memory
# ---------------------------------------------------------------------------


@mcp.tool()
def write_session_memory(
    task: str,
    workflow_type: str,
    score: float,
    iterations: int,
    files_changed: list[str],
    design_decisions_count: int,
    notes: str,
    version: str,
) -> dict:
    """Append a session entry to orchestrator-memory.md with automatic archival.

    If the Active Log already has 5 entries, the oldest is moved to the
    Archive section as a one-liner before appending the new entry.

    Args:
        task: Description of the task performed.
        workflow_type: One of feature, bugfix, app, refactor.
        score: Weighted review score (e.g. 4.2).
        iterations: Number of review iterations (0 = passed first time).
        files_changed: List of key file names changed.
        design_decisions_count: Number of design decisions captured.
        notes: Any notable issues or context.
        version: Version string after bump, or "unchanged".

    Returns:
        Dict with written status and any archived_entry.
    """
    if not ORCHESTRATOR_MEMORY_FILE.exists():
        ORCHESTRATOR_MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        ORCHESTRATOR_MEMORY_FILE.write_text(
            "# Orchestrator Session Memory\n\n"
            "## Active Log\n\n_No sessions recorded yet._\n\n"
            "## Archive\n\n_No archived sessions yet._\n"
        )

    content = ORCHESTRATOR_MEMORY_FILE.read_text()
    today = datetime.now().strftime("%Y-%m-%d")
    passed = "PASS" if score >= PASS_THRESHOLD else "FAIL"

    files_summary = ", ".join(files_changed[:6])
    if len(files_changed) > 6:
        files_summary += f" (+{len(files_changed) - 6} more)"

    new_entry = (
        f"\n### [{today}] {workflow_type.capitalize()}: {task}\n"
        f"- **Version:** {version}\n"
        f"- **Review Score:** {score}/5 {passed}\n"
        f"- **Review Iterations:** {iterations}\n"
        f"- **Files Changed:** {len(files_changed)} ({files_summary})\n"
        f"- **Design Decisions:** {design_decisions_count} captured\n"
        f"- **Notes:** {notes}\n"
    )

    # Count existing active log entries (### headers after "## Active Log")
    active_section_match = re.search(
        r"(## Active Log.*?)(## Archive)", content, re.DOTALL
    )
    archived_entry = None

    if active_section_match:
        active_section = active_section_match.group(1)
        entry_headers = re.findall(r"### \[(\d{4}-\d{2}-\d{2})\] (.+)", active_section)

        if len(entry_headers) >= 5:
            # Archive the oldest entry (first one found)
            oldest_date = entry_headers[0][0]
            oldest_desc = entry_headers[0][1]

            # Extract the oldest entry's score for the archive one-liner
            oldest_pattern = re.compile(
                rf"### \[{re.escape(oldest_date)}\] {re.escape(oldest_desc)}\n"
                r"((?:- \*\*.*\n)*)",
            )
            oldest_match = oldest_pattern.search(content)
            oldest_score = ""
            if oldest_match:
                score_line = re.search(
                    r"\*\*Review Score:\*\* ([\d.]+/5 (?:PASS|FAIL))",
                    oldest_match.group(1),
                )
                oldest_score = score_line.group(1) if score_line else ""
                # Remove the oldest entry from active log
                content = content[: oldest_match.start()] + content[oldest_match.end() :]

            # Build archive one-liner
            # Extract workflow type and task from the header
            wf_match = re.match(r"(\w+):\s*(.+)", oldest_desc)
            if wf_match:
                wf_type = wf_match.group(1)
                wf_task = wf_match.group(2)
            else:
                wf_type = "Unknown"
                wf_task = oldest_desc

            archived_entry = f"{oldest_date} {wf_type} {oldest_score} {wf_task}"

            # Replace placeholder or append to archive
            if "_No archived sessions yet._" in content:
                content = content.replace(
                    "_No archived sessions yet._", archived_entry
                )
            else:
                # Insert after the ## Archive heading line
                archive_pos = content.find("## Archive")
                if archive_pos != -1:
                    rest = content[archive_pos:]
                    # Find end of the heading line
                    newline_pos = rest.find("\n")
                    if newline_pos != -1:
                        insert_at = archive_pos + newline_pos
                        content = content[:insert_at] + "\n" + archived_entry + content[insert_at:]
                    else:
                        content = content + "\n" + archived_entry + "\n"

    # Remove placeholder in active log if present
    content = content.replace("_No sessions recorded yet._", "")

    # Insert new entry before "## Archive"
    archive_marker = "## Archive"
    archive_pos = content.find(archive_marker)
    if archive_pos != -1:
        content = (
            content[:archive_pos].rstrip() + "\n" + new_entry + "\n" + content[archive_pos:]
        )
    else:
        # No archive section, just append
        content = content.rstrip() + "\n" + new_entry

    ORCHESTRATOR_MEMORY_FILE.write_text(content)

    return {
        "written": True,
        "archived_entry": archived_entry,
    }


# ---------------------------------------------------------------------------
# 4. track_agent_dispatch
# ---------------------------------------------------------------------------


@mcp.tool()
def track_agent_dispatch(agent_name: str, phase: str, status: str) -> dict:
    """Track an agent dispatch in the pipeline log.

    Args:
        agent_name: Name of the agent dispatched (e.g. "ios-architect").
        phase: Pipeline phase (e.g. "Phase 2 - Architecture").
        status: Status string (e.g. "complete", "failed", "in_progress").

    Returns:
        Dict with tracked status and current dispatch log.
    """
    global _dispatch_log

    entry = {
        "agent": agent_name,
        "phase": phase,
        "status": status,
        "timestamp": datetime.now().isoformat(),
    }
    _dispatch_log.append(entry)

    # Persist to state file
    state = _load_state()
    state.setdefault("dispatch_log", []).append(entry)
    _save_state(state)

    return {
        "tracked": True,
        "dispatch_log": _dispatch_log,
    }


# ---------------------------------------------------------------------------
# 5. get_pipeline_status
# ---------------------------------------------------------------------------


@mcp.tool()
def get_pipeline_status() -> dict:
    """Get the current pipeline status from persisted state.

    Returns:
        Dict with completed_phases, pending_phases, dispatched_agents,
        and current_phase.
    """
    state = _load_state()
    dispatch_log = state.get("dispatch_log", [])
    checkpoints = state.get("checkpoints", {})

    completed_phases = list(checkpoints.keys())
    dispatched_agents = [
        {"agent": e["agent"], "phase": e["phase"], "status": e["status"]}
        for e in dispatch_log
    ]

    all_phases = [
        "Phase 1 - Research",
        "Phase 2 - Architecture",
        "Phase 3 - Implementation",
        "Phase 4 - Testing",
        "Phase 5 - Review",
        "Phase 6 - Ship",
    ]
    pending = [p for p in all_phases if p not in completed_phases]
    current = pending[0] if pending else None

    return {
        "completed_phases": completed_phases,
        "pending_phases": pending,
        "dispatched_agents": dispatched_agents,
        "current_phase": current,
    }


# ---------------------------------------------------------------------------
# 6. save_checkpoint
# ---------------------------------------------------------------------------


@mcp.tool()
def save_checkpoint(
    phase: str, output_summary: str, task: str, workflow_type: str
) -> dict:
    """Save a pipeline checkpoint for resume capability.

    Serializes the current pipeline state including completed phases,
    their output summaries, task description, workflow type, and dispatch log.

    Args:
        phase: Name of the phase just completed.
        output_summary: Brief summary of the phase's output.
        task: The original task description.
        workflow_type: The detected workflow type.

    Returns:
        Dict with saved status and checkpoint file path.
    """
    state = _load_state()
    state["task"] = task
    state["workflow_type"] = workflow_type
    state.setdefault("checkpoints", {})[phase] = {
        "output_summary": output_summary,
        "completed_at": datetime.now().isoformat(),
    }
    state["last_completed_phase"] = phase
    _save_state(state)

    return {
        "saved": True,
        "checkpoint_file": str(STATE_FILE),
    }


# ---------------------------------------------------------------------------
# 7. load_checkpoint
# ---------------------------------------------------------------------------


@mcp.tool()
def load_checkpoint() -> dict:
    """Load a previously saved pipeline checkpoint.

    Returns:
        Dict with has_checkpoint flag and full state if available,
        or {has_checkpoint: false} for a fresh run.
    """
    global _dispatch_log

    state = _load_state()
    if not state or "task" not in state:
        return {"has_checkpoint": False}

    # Restore in-memory dispatch log
    _dispatch_log = state.get("dispatch_log", [])

    checkpoints = state.get("checkpoints", {})
    outputs = {phase: cp["output_summary"] for phase, cp in checkpoints.items()}

    return {
        "has_checkpoint": True,
        "task": state.get("task", ""),
        "workflow_type": state.get("workflow_type", ""),
        "last_completed_phase": state.get("last_completed_phase", ""),
        "outputs": outputs,
        "dispatch_log": _dispatch_log,
    }


# ---------------------------------------------------------------------------
# 8. clear_checkpoint
# ---------------------------------------------------------------------------


@mcp.tool()
def clear_checkpoint() -> dict:
    """Clear the pipeline state file after a successful Ship phase.

    Returns:
        Dict with cleared status.
    """
    global _dispatch_log
    _dispatch_log = []

    if STATE_FILE.exists():
        STATE_FILE.unlink()
        return {"cleared": True}
    return {"cleared": True, "note": "No state file existed"}


# ---------------------------------------------------------------------------
# 9. detect_workflow_type
# ---------------------------------------------------------------------------


@mcp.tool()
def detect_workflow_type(task_description: str) -> dict:
    """Detect the workflow type from a task description.

    Priority: explicit flags (--feature, --bugfix, etc.) > keyword matching
    > default "feature".

    Args:
        task_description: The raw task description from $ARGUMENTS.

    Returns:
        Dict with workflow type, confidence, and matched keywords.
    """
    text = task_description.lower().strip()

    # Check explicit flags first
    for flag, workflow in WORKFLOW_FLAGS.items():
        if flag in text:
            cleaned = text.replace(flag, "").strip()
            return {
                "workflow": workflow,
                "confidence": 1.0,
                "matched_keywords": [flag],
                "cleaned_description": cleaned or text,
            }

    # Keyword matching — check in priority order (app > bugfix > refactor > feature)
    for workflow in ["app", "bugfix", "refactor", "feature"]:
        keywords = WORKFLOW_KEYWORDS[workflow]
        matched = [kw for kw in keywords if kw in text]
        if matched:
            return {
                "workflow": workflow,
                "confidence": min(0.6 + 0.1 * len(matched), 0.95),
                "matched_keywords": matched,
                "cleaned_description": task_description.strip(),
            }

    # Default to feature
    return {
        "workflow": "feature",
        "confidence": 0.3,
        "matched_keywords": [],
        "cleaned_description": task_description.strip(),
    }


# ---------------------------------------------------------------------------
# 10. get_project_version
# ---------------------------------------------------------------------------


@mcp.tool()
def get_project_version(project_path: str) -> dict:
    """Extract the current version and build number from an Xcode project.

    Searches for Info.plist or .xcconfig files and extracts
    CFBundleShortVersionString and CFBundleVersion.

    Args:
        project_path: Path to the Xcode project directory.

    Returns:
        Dict with version, build number, and source file path.
    """
    project = Path(project_path).expanduser()
    results = []

    # Search for .xcconfig files first (more modern)
    skip_dirs = {"DerivedData", "build", "Pods", ".build"}
    for xcconfig in project.rglob("*.xcconfig"):
        if skip_dirs & set(xcconfig.parts):
            continue
        content = xcconfig.read_text()
        version = None
        build = None
        ver_match = re.search(
            r"MARKETING_VERSION\s*=\s*([\d.]+)", content
        )
        build_match = re.search(
            r"CURRENT_PROJECT_VERSION\s*=\s*(\d+)", content
        )
        if ver_match:
            version = ver_match.group(1)
        if build_match:
            build = int(build_match.group(1))
        if version or build:
            results.append({
                "version": version or "unknown",
                "build": build or 0,
                "source_file": str(xcconfig),
            })

    # Search for Info.plist files
    for plist in project.rglob("Info.plist"):
        if skip_dirs & set(plist.parts):
            continue
        content = plist.read_text()
        version = None
        build = None

        # XML plist parsing via regex (avoids plistlib binary issues)
        ver_match = re.search(
            r"<key>CFBundleShortVersionString</key>\s*<string>([^<]+)</string>",
            content,
        )
        build_match = re.search(
            r"<key>CFBundleVersion</key>\s*<string>([^<]+)</string>",
            content,
        )
        if ver_match:
            version = ver_match.group(1)
        if build_match:
            try:
                build = int(build_match.group(1))
            except ValueError:
                build = 0
        if version or build:
            results.append({
                "version": version or "unknown",
                "build": build or 0,
                "source_file": str(plist),
            })

    if results:
        # Return the first result as primary, all as targets
        primary = results[0]
        primary["all_targets"] = results if len(results) > 1 else None
        return primary

    return {
        "version": "unknown",
        "build": 0,
        "source_file": None,
        "error": "No Info.plist or .xcconfig found",
    }


# ---------------------------------------------------------------------------
# 11. bump_version
# ---------------------------------------------------------------------------


@mcp.tool()
def bump_version(project_path: str, bump_type: str, target_file: str) -> dict:
    """Bump the project version and/or build number.

    Args:
        project_path: Path to the Xcode project directory (unused if target_file is absolute).
        bump_type: One of "major", "minor", "patch", or "build".
        target_file: Absolute path to the file to modify (.xcconfig or Info.plist).

    Returns:
        Dict with old/new version, old/new build, and file modified.
    """
    target = Path(target_file).expanduser()
    if not target.exists():
        return {"error": f"File not found: {target_file}"}

    content = target.read_text()
    old_version = "0.0.0"
    old_build = 0
    new_version = old_version
    new_build = 0

    if target.suffix == ".xcconfig":
        # Parse xcconfig
        ver_match = re.search(r"MARKETING_VERSION\s*=\s*([\d.]+)", content)
        build_match = re.search(r"CURRENT_PROJECT_VERSION\s*=\s*(\d+)", content)

        if ver_match:
            old_version = ver_match.group(1)
        if build_match:
            old_build = int(build_match.group(1))

        new_version = _compute_new_version(old_version, bump_type)
        new_build = old_build + 1

        if ver_match and bump_type != "build":
            content = content.replace(
                ver_match.group(0),
                f"MARKETING_VERSION = {new_version}",
            )
        if build_match:
            content = content.replace(
                build_match.group(0),
                f"CURRENT_PROJECT_VERSION = {new_build}",
            )

    elif target.name == "Info.plist":
        # Parse Info.plist
        ver_match = re.search(
            r"(<key>CFBundleShortVersionString</key>\s*<string>)([^<]+)(</string>)",
            content,
        )
        build_match = re.search(
            r"(<key>CFBundleVersion</key>\s*<string>)([^<]+)(</string>)",
            content,
        )

        if ver_match:
            old_version = ver_match.group(2)
        if build_match:
            try:
                old_build = int(build_match.group(2))
            except ValueError:
                old_build = 0

        new_version = _compute_new_version(old_version, bump_type)
        new_build = old_build + 1

        if ver_match and bump_type != "build":
            content = content.replace(
                ver_match.group(0),
                f"{ver_match.group(1)}{new_version}{ver_match.group(3)}",
            )
        if build_match:
            content = content.replace(
                build_match.group(0),
                f"{build_match.group(1)}{new_build}{build_match.group(3)}",
            )
    else:
        return {"error": f"Unsupported file type: {target.suffix}"}

    target.write_text(content)

    return {
        "old_version": old_version,
        "new_version": new_version if bump_type != "build" else old_version,
        "old_build": old_build,
        "new_build": new_build,
        "file_modified": str(target),
    }


def _compute_new_version(version: str, bump_type: str) -> str:
    """Compute a new semver version string."""
    parts = version.split(".")
    while len(parts) < 3:
        parts.append("0")
    major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])

    if bump_type == "major":
        return f"{major + 1}.0.0"
    elif bump_type == "minor":
        return f"{major}.{minor + 1}.0"
    elif bump_type == "patch":
        return f"{major}.{minor}.{patch + 1}"
    else:  # build
        return version


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run(transport="stdio")
