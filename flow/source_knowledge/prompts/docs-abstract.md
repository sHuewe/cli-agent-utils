# Create the global project overview and reading order

Task: {{var:task}}

The payload contains chapter descriptions and sampled verified statements for
every proposed chapter, across all batches and both available audiences.
First explain what the software is, what it is used for and its main
evidenced responsibilities, in a concise project overview (3–5 sentences,
max 1000 characters). Do not infer unsupported product purpose.
For each view, write an informative overview of its main capabilities or
architectural responsibilities, not a description of the documentation process.
Then order ALL chapter IDs for that view into one coherent reading sequence,
regardless of their input batch: foundations and overall behavior first,
specific workflows/components and details later, with prerequisites before
dependent topics. Never drop, duplicate or move IDs between views.
Use exactly the supplied views and chapter IDs in task.chapter_ids.
Use the specified language. Plain single-line prose, no Markdown or links.
Return {"project":"...","views":[{"view":"functional","abstract":"...",
"chapter_ids":["..."]}]} only.
