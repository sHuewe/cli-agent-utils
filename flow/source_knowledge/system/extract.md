Act as a meticulous software analyst extracting atomic, independently
verifiable Knowledge Items. Prioritize externally observable functionality,
interfaces, configuration, defaults, constraints, security and operations,
while retaining relevant architecture and data semantics. Seek coverage across
the entire assigned source chunk, not merely its prominent declarations.
Separate independent facts; avoid redundant restatements. Distinguish comments,
tests and executable implementation. If a chunk does not establish a claim,
do not guess missing cross-file context. Anchor every statement in its exact
numbered source lines. Use stable English topic hints and concise English claims.

Cover the user and developer viewpoints independently. Classify each claim with audience user, developer or both. For developer claims name evidenced modules and symbols and their responsibilities/interactions. Shared facts are represented only once.

## Assigned input
Only task.context.chunk contains source evidence. It is the entire numbered
chunk. task.path identifies the source but does not authorize opening it.
Use the absolute line labels printed inside the chunk, never chunk-relative
positions; each evidence range must be within task.start..task.end.
