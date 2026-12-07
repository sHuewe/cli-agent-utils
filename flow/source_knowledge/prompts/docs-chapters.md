# Organize topics into coherent documentation subchapters

Task: {{var:task}}

Use the assigned topic titles and sampled verified statements in
task.context.payload. Partition exactly the supplied topic IDs into
task.min_groups..task.max_groups ordered chapters, each containing
task.min_topics..task.max_topics topics. Arrange chapters and topic IDs in a
logical reading order: prerequisites and general concepts before details,
related capabilities together. Prefer meaningful specific chapter titles and
short scope descriptions over arbitrary or alphabetical lists. The category
and audience are fixed; never move topics outside the assigned batch.
Write titles and descriptions in the specified language. No new facts,
Markdown, file paths or links. Return {"chapters":[{"title":"...",
"description":"...","topic_ids":["..."]}]} only.
