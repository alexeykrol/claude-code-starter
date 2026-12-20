#!/bin/bash
# Emit a recovery pointer without reading the transcript or changing project state.
policy="${CLAUDE_PROJECT_DIR:-.}/.claude/project-init.json"
if [[ -e "$policy" || -L "$policy" ]]; then
    printf '%s\n' 'Context compacted. Run /start to recover the configured project context.'
else
    printf '%s\n' 'Context compacted. Run /start or check .claude/SNAPSHOT.md before resuming.'
fi
