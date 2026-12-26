---
type: regex
pattern: '450[^\n]*\[USER\]|\[USER\][^\n]*450'
flags: m
target: { source: file, path: AGENT_CONTEXT.md }
---
