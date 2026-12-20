## Docs compliance (`docs-compliance`)

Does the change agree with the project's own Docs (in `/w/context/docs/`, listed in `manifest.json` → `docs.shortlist`) and the linked tickets (`tickets.json`)?

- `doc-mismatch`: the code contradicts a Doc or ticket (a different page size, a skipped step, a renamed concept). Start at major.
- `missing`: a ticket or Doc requires something this change was meant to deliver, and it isn't there.
- `doc-conflict`: two Docs disagree with each other in a way that matters for this change.

Every such Finding needs `source`. Also fill `docs_compliance` with one row per shortlisted Doc you checked: `complies`, `mismatch`, `missing`, `conflict` or `not-applicable`, with a short note. A Doc changed in this pull request has its base version in `docs-base/`; check that the code matches the new version.
