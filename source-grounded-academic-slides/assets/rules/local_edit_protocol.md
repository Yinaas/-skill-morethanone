# Local editing and rollback protocol

1. Edit the full `plan.json`, not an isolated text fragment. Keep the same slide count and all evidence locators.
2. Before changing a page, create a snapshot with `snapshot.py create`; state what, why, and how to roll back.
3. For page-level editing, call `build_deck.py --existing /app/output/deck.pptx --only-slide N --out /app/output/deck.pptx`. The target is one-based. For object-level text editing, add `object_edit:{shape,text,statement_type,evidence}` to that slide and pass `--only-shape "exact existing shape name"`; the builder changes only that shape's text and leaves other shapes and notes untouched.
4. The builder uses an allowlist for the target slide/relationships/notes and required package registrations, restores every other pre-existing package part byte-for-byte, and re-adds protected parts dropped by serialization. A changed or missing non-target part is an error, not a cosmetic difference.
5. Rerun the numeric audit, full-deck layout/template checks, and PDF/PNG export after every local edit. Page-local intent does not relax whole-deck invariants.
6. Create another snapshot after the edit, generate the page diff, inspect the new target PNG and neighboring pages, and mark the delivered version only after checks finish.
7. To roll back, restore the selected snapshot's plan and deck using its manifest instructions, rerun all checks, and mark that snapshot as final. Never overwrite an existing snapshot directory.

The protocol does not treat a successful file save as proof of visual quality. Inspect actual rendered pages for clipping, font substitution, figure legibility, and unexpected inheritance from the starting deck.
