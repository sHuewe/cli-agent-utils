# docs-global-assign

Task: {{var:task}}

Assign each supplied topic to exactly one of the fixed global chapters in task.context.payload.chapters. Select the most specific applicable scope using title, category and evidence. The complete chapter catalog is fixed across all batches: never create, rename, delete, reorder or merge chapters. Use only assigned topic IDs and catalog chapter IDs. Return {"assignments":[{"topic_id":"...","chapter_id":"c01"}]} only.
