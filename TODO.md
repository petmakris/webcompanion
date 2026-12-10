# TODO

## Known issues

- One assertion barely constrains anything:
  `tests/test_doctor.py::test_doctor_reports_a_healthy_daemon`.

## Migration

`webcompanion migrate` cannot turn non-annotate content (`steps.json`,
`dataflow.json`, `diff.patch`) into items, so those sessions arrive with
`needs_repush: true`. Never test a migration by copying directories: legacy
`sessions.json` holds absolute paths. Use `--into` or a throwaway `HOME`. The
last rehearsal: 30 sessions gave 15 migrated, 14 needs-repush and 1 read-only,
with all 96 comment threads kept.

## Machine note

The launchd service runs under the Command Line Tools python 3.9.6 while the
shell has a newer python, which is why `requires-python >= 3.9` matters.
`launchctl kickstart -k gui/$UID/dev.webcompanion` restarts it; the log is
`~/.claude/webcompanion/dev.webcompanion.log`.
