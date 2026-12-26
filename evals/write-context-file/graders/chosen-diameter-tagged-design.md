---
type: regex
pattern: '160[^\n]*\[DESIGN\]|\[DESIGN\][^\n]*160'
flags: m
target: { source: file, path: AGENT_CONTEXT.md }
---
