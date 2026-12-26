---
type: regex
pattern: '^#+ .*Open questions.*\n+(?:[^#\n].*\n+)*?\s*(?:[-*]|\d+[.)])\s+\S'
flags: m
target: { source: file, path: AGENT_CONTEXT.md }
---
