# Contributing

Thanks for considering a contribution. This project has a few hard rules
that keep it trustworthy; changes that weaken them will not be merged.

## Ground rules

1. **Zero dependencies, stdlib only, no network.** The engine must keep
   running offline on a stock Python 3.10+.
2. **Records are immutable once accepted.** New features must extend the
   ledgered mutation set (`accept`, `reject`, `resolve`, `repair`), never
   add an edit path.
3. **Untrusted record text stays data.** Any rendering change must keep
   escaping HTML, pipes and link syntax; any parsing change must keep
   treating fields as inert strings.
4. **Bounded inputs.** Every new field needs a length cap and a test for
   it. Every new file path needs the symlink refusal and confinement
   checks.
5. **Honesty over polish.** No fabricated statistics, no success claims
   a test does not prove, no hidden limitations.

## Workflow

- `cd tests && python3 -m unittest discover` - must pass.
- `bash examples/replay.sh` - must be byte-identical (update committed
  outputs only via `bash examples/make-examples.sh`).
- Add tests for every bug fix (regression) and every new rule.
- Keep `SKILL.md` and `references/` in sync with behavior changes.
- One logical change per PR, with a CHANGELOG entry.

## Reporting security issues

See [SECURITY.md](SECURITY.md) - please do not open public issues for
vulnerabilities.
