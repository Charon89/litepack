# Test

**Test** (Ctrl+Shift+T) checks that the open archive is whole. It reads every part and compares it with the
hashes stored in the archive. It changes nothing. It also runs for the `--test` command-line option of the app,
and for several archives in turn ("Archive N of M: NAME").

## What you see

While it runs the dialog says "Testing NAME…" with progress and **Cancel**.

- Passed: "NAME: passed. N entries, N chunks, N blocks." followed by "Every chunk was decoded and matched its
  hash."
- Without the password of an encrypted archive: "Tested without the password: only the frame hashes and the
  recovery records were checked, not the content." **Unlock…** asks for the password in the password box and tests
  again.
- Failed: "NAME: the test found a problem." with the entries that failed. **Check and repair…** goes to
  [Check and repair](check.md).
- Cancelled: "NAME: the test was cancelled."

Test works on archives in other formats too. The other maintenance buttons only work on `.lpk` archives.

On the command line: [`lpk t`](../cli/lpk.md#lpk-t).

{{#include ../footer.md}}
