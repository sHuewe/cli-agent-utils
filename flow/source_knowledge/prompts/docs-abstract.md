# Write a short evidence-grounded project abstract

Task: {{var:task}}

Use only the sampled verified statements in task.context.payload. Write a
concise abstract (roughly 3–5 sentences, max 1000 characters) explaining what
the software is, what it is used for and its main evidenced responsibilities.
Where the sample does not establish a product purpose, summarize only what
the evidence supports; do not infer missing facts. Also write one shorter
audience-specific abstract for each supplied view, explaining what that
document covers. Keep functional and technical perspectives distinct.
Use the specified language. Plain single-line prose, no Markdown or links.
Return {"project":"...","views":[{"view":"functional","abstract":"..."}]}
with exactly the supplied views, unchanged.
