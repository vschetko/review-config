## Docs compliance (`docs-compliance`)

Does the change agree with the project's own Docs (in `/w/context/docs/`, listed in `manifest.json` → `docs.shortlist`) and the linked tickets (`tickets.json`)?

- `doc-mismatch`: the code contradicts a Doc or ticket (a different page size, a skipped step, a renamed concept). Start at major.
- `missing`: a ticket or Doc requires something this change was meant to deliver, and it isn't there.
- `doc-conflict`: two Docs disagree with each other in a way that matters for this change.

Every such Finding needs `source` with `kind: doc` and the Doc's path as `ref` (or `kind: ticket` and `#N`). Also fill `docs_compliance` with one row per shortlisted Doc you checked: `complies`, `mismatch`, `missing`, `conflict` or `not-applicable`, with a short note.

The table and the Findings must agree. Use `mismatch`, `missing` or `conflict` for a Doc only when you also report a Finding of that kind whose `source.ref` is that Doc. If the gap you noticed is minor or belongs to another Aspect (a naming issue, say), report it there and mark the Doc `complies` or `not-applicable`, saying why in the note. Rows that claim a problem without such a Finding are shown as "not confirmed". A Doc changed in this pull request has its base version in `docs-base/`; check that the code matches the new version.
