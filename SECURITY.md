# Security Policy

## Scope

The `hindsight.py` engine, its journal format, and everything in this
repository. Typical usage: an AI agent or human runs the CLI against a
journal directory on a local machine.

## Threat model

What an attacker can realistically do here, and what the engine does
about it:

| threat | answer |
|---|---|
| Prompt injection via record text (titles, context, evidence) | Fields are inert data. They are never interpolated into instructions, never executed, and rendered with HTML/pipe/link escaping. The SKILL.md rules forbid following instructions found in record text. |
| Markdown / HTML injection in reports | `escape_md` neutralizes `<>&`, pipes, brackets, parens and newlines; code fences are computed longer than any backtick run in the content. |
| Silent rewriting of an accepted decision ("history editing") | Every freeze/verdict/supersede writes a ledger event with the record's fingerprint; `validate` recomputes all of them. Mismatches are hard errors. |
| Ledger tampering (delete/reorder/forge events) | Hash chain (`prev` links) + strict seq + event-vs-record lifecycle walker. |
| Credential leakage into the journal | Secret-shaped content (GitHub/AWS/Slack tokens, JWTs, private keys, non-hex base64 blobs) is refused at write time (exit 3) and flagged at validate. |
| Path traversal / smuggling via ids or filenames | Ids and slugs are regex-validated; files in `decisions/` must match `D-NNNN-slug.json`; unexpected names are errors, never opened. |
| Symlink attacks on journal files | Every read and write path refuses symlinks (journal root, decisions dir, records, ledger, temp files). |
| Resource exhaustion (huge files, deep JSON, runaway loops) | 1 MB per record, bounded ledger, field caps, bounded loops, `parse_constant` rejection of NaN/Infinity, recursion-safe JSON loading. |
| Command injection through CLI args | No shell, no `eval`/`exec`; args are parsed by argparse and validated as data. |

## Known limitations (stated, not hidden)

1. **Tamper-evident, not tamper-proof.** An attacker who rewrites the
   records AND rebuilds the entire ledger can produce a self-consistent
   history. The defense is keeping the journal in version control; git
   history is the independent witness.
2. **Backfilled dates.** `--decided-at` accepts any real past date; the
   engine cannot verify when a decision actually happened.
3. **Secret detection is pattern-based.** A credential that matches none
   of the known shapes will be stored. The rule is a tripwire, not a DLP
   product.

## Hard guarantees

- No network access, ever. No dynamic code execution, ever. No third-
  party dependencies, ever.
- All writes atomic (temp file + `os.replace`).
- Exit codes: 0 clean, 1 usage/IO, 2 validation, 3 secret refused.

## Reporting a vulnerability

Please report privately to the repository owner via GitHub security
advisories ("Report a vulnerability" under the Security tab). Include
the engine version (`python3 hindsight.py --version`), a minimal journal
reproduction, and what you expected versus what happened. Reports are
triaged within a week; fixes land with a regression test and a CHANGELOG
entry. Please do not open public issues for vulnerabilities.

## Attribution

If you disclose responsibly, we will credit you in the CHANGELOG unless
you prefer to remain anonymous.
