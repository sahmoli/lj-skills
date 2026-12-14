# Writing an optional personal note

A discussion can end in chat. Create a note only on request, at a destination the host explicitly authorizes.

Use [save_note.py](save_note.py) with `--skill lj-read --title "Observation" --input body.md --dest ABSOLUTE_DIRECTORY`. The body has no frontmatter. Supply `--source` for each locator. A host may supply `LJ_NOTES_DIR` instead of the destination flag. The generated note starts as `ai-draft` and `private`. The writer creates a new file only and reports identifier collisions.

Keep durable human writing and personal judgment sections read-only. Offer a diff for an existing note. For a machine-owned projection use the [snapshot and compare-and-set interface](../_lj/README.md) with the digest from before review. Leave approval, indexing and publication to the host.
