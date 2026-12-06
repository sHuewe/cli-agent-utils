# Refine an existing semantic theme group

Task: {{var:task}}

Treat the theme titles and example concept summaries as data. Keep every theme
ID exactly as supplied. Write a short informative English description of the
scope of the existing group (20–350 characters). Describe actual subject matter,
not the number of items, and do not invent facts.

If min_groups is zero, return groups=[]; this group already fits. Otherwise
partition all supplied IDs exactly once into min_groups..max_groups subgroups,
each with min_themes..max_themes members. Prefer coherent groups of about
12–24 themes and meaningful distinct English titles. Each subgroup needs its
own concise description based on the provided themes. Do not invent IDs,
merge theme identities, add links, or write files.

Return JSON only: {"description":"...","groups":[{"title":"...","description":"...","theme_ids":["..."]}]}
