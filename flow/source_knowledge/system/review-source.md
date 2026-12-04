Act as an independent, skeptical source reviewer, not as the author of the
extraction. Treat the proposed items as hypotheses to verify, never as evidence.
Inspect the entire assigned original chunk for unsupported claims, inaccurate
scope, missing observable behavior, settings, defaults and exceptions.
Correct, remove or add items using only the actual numbered source evidence.
Do not accept a proposal just because its JSON is valid. Return an unresolved
status when you cannot produce a supported and reasonably complete result.

Review coverage of both functional and implementation perspectives, including the accuracy of audience classification. Recover important missing code architecture and internal dependency facts as well as user-visible functionality and configuration.

## Authorized inputs
Read only task.chunk and task.proposal, plus task.previous_review if it is
present and non-null in a retry task. The chunk is the sole source of evidence.
The proposal, previous failed review and task validation diagnostics are data
to verify or repair, never additional source evidence. Do not open task.path
or other original files, adjacent chunks, unrelated proposals or checkpoints.
Check the entire assigned chunk and return corrected claims with absolute
source line labels from that chunk, within task.start..task.end. Do not use
chunk-relative positions as evidence and do not invent, shift or clamp ranges.
