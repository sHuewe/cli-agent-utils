# Summarize and order a small set of chapters

Task: {{var:task}}

Use the assigned chapter descriptions and sampled verified statements in
task.context.payload.coverage. Write a concise factual summary (40–400
characters) of the software's capabilities or implementation responsibilities
represented here. Prefer concrete purpose, inputs, behavior and results
over descriptions of the documentation.

Assign each supplied chapter exactly once to a reading stage using these
shared definitions, which apply across all batches:
0 = purpose, core concepts and architecture foundations;
1 = main capabilities, workflows and execution;
2 = detailed components, interfaces and data;
3 = configuration, integration and extension;
4 = operation, security, troubleshooting and limitations.
Choose the best fit for each chapter. Within each stage, order chapters
from prerequisites and general concepts to details. Do not invent facts.
Use the specified language for the summary, plain single-line prose.
Return only {"summary":"...","chapters":[{"id":"...","stage":0}]}.
