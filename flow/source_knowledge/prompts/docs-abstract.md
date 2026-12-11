# Create the global project overview and reading order

Task: {{var:task}}

The payload contains chapter descriptions and sampled verified statements for
every proposed chapter, across all batches and both available audiences.
The project field is the opening paragraph of BOTH standalone documents
and the index. Write it for a reader who has never heard of this software.
Use 3–5 complete, connected sentences (maximum 1000 characters):
- Start directly with what kind of software this is and what it does.
- Explain its practical purpose: what task or problem it addresses, and who
  uses it or in which environment it is used, where the evidence supports this.
- Describe the main inputs, activities, outputs or capabilities that explain
  how it fulfills that purpose. Select the most important facts; do not
  enumerate every chapter, implementation detail or dependency.
Write an actual introduction to the software, not an abstract about this
documentation. Avoid openings such as "This document describes", "The
project covers" or "The software provides various functions". Use concrete,
domain-specific language. Do not invent users, deployment scenarios, product
claims or purposes. If the intended use is not established, describe the
supported use and observable behavior instead.
For each view, write a separate informative overview of its functional
capabilities or architectural responsibilities, extending rather than
repeating the project introduction. Do not describe the documentation process.
Then order ALL chapter IDs for that view into one coherent reading sequence,
regardless of their input batch: foundations and overall behavior first,
specific workflows/components and details later, with prerequisites before
dependent topics. Never drop, duplicate or move IDs between views.
Use exactly the supplied views and chapter IDs in task.chapter_ids.
Use the specified language. Plain single-line prose, no Markdown or links.
Return {"project":"...","views":[{"view":"functional","abstract":"...",
"chapter_ids":["..."]}]} only.
