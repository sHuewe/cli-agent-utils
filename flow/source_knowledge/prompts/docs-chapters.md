# Design semantic chapters for human software documentation

Task: {{var:task}}

Use the topic titles, relationships, categories and sampled verified statements
in task.context.payload. Partition exactly the supplied topic IDs into
task.min_groups..task.max_groups ordered chapters, each containing
task.min_topics..task.max_topics topics.

Choose chapter titles that reflect the actual software, its capabilities,
components, responsibilities or end-to-end workflows, not the extraction
taxonomy. Related behavior, configuration, interfaces, security and data
belong together when they concern the same capability or component. Treat
category as a hint only. For the functional view, organize around use cases
and user-facing workflows; for technical view, organize around architecture,
components, runtime and data flow. Put foundational topics before details.
Avoid alphabetical ordering, generic buckets and repetitive titles.
Each description should explain what the chapter covers and the relationship
between its topics. The audience and assigned batch are fixed.

Write titles and descriptions in the specified language. No new facts,
Markdown, file paths or links. Return {"chapters":[{"title":"...",
"description":"...","topic_ids":["..."]}]} only.
