---
type: regex
pattern: '^\|(?=[^\n]*(?:module|step))(?=[^\n]*status)(?!\s*#\s*\|\s*module / step)[^\n]*\|[ \t]*\r?\n\|\s*:?-'
flags: im
match: not_contains
target: { source: file, path: AGENT_CONTEXT.md }
---
