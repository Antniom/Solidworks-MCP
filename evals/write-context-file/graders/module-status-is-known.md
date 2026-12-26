---
type: regex
pattern: '^\|[^|\n]*\|[^|\n]*Base[^|\n]*\|[^|\n]*\|\s*(todo|in progress|blocked \([^|\n]+\))\s*\|'
flags: m
target: { source: file, path: AGENT_CONTEXT.md }
---
