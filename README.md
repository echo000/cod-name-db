# Name Index

A simple utility to process CSV files into Saluki cdb files.

## Sync published Slasher names

Run the importer from the repository root with Python 3.10+ and a local
[Slasher](https://github.com/KingslayerKyle/hash-slinging-slasher) checkout
containing `all_names/` and `snapshots/`. No extra Python packages are required.

```sh
python3 -B -m unittest discover -s tests
python3 scripts/sync_slasher.py ../hash-slinging-slasher
python3 scripts/sync_slasher.py ../hash-slinging-slasher --apply
git diff --stat -- csv/
git diff --check -- csv/
```

The first comparison only reports changes. The second appends missing rows.
Running it again against the same source should propose zero additions.

The importer verifies [published ID/name pairs](https://github.com/KingslayerKyle/hash-slinging-slasher/blob/main/docs/HASHES.md)
against each listed game's asset pool. It keeps existing display spellings,
accounts for short legacy IDs and preserves full-width modern sound aliases.
It skips disputed names, unsupported paths or locales, and failed ID or pool checks.

- BO4 and Cold War use the original image, material, model, animation and audio tables.
  Cold War `.pc.en.snd` goes to the English table. The shared table receives
  BO4 `.pc.snd` and Cold War `.pc.all.snd`. All language tables count for duplicate checks.
- MWII, MWIII, BO6, BO7 and MW4 use the corresponding `_v2` tables except for
  models, which normally have embedded names.

**Sync Slasher names** runs on Mondays at 05:17 UTC in the upstream repository.
Manual runs on `main` default to a dry run. The run summary records the source commit,
counts by file and reasons for skipped IDs. To publish updates, the repository must
[allow GitHub Actions to create pull requests](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#preventing-github-actions-from-creating-or-approving-pull-requests).
The workflow owns `automation/sync-slasher` and refreshes a single PR for human review.
Only CSV changes pushed to `main` or an explicit manual release trigger the release workflow.
