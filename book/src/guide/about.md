# About LitePack

**About LitePack**, opened from [Settings](settings.md), shows facts about the copy you run.

- The version and the licence (Apache-2.0 or MIT).
- Whether the copy is portable (it keeps its settings and data in the `data` folder beside it) or installed. It
  shows the settings file's path, and an installed copy shows its folder.
- **LitePack on the web**: links to the documentation, the [privacy](../privacy.md) and
  [security](../security.md) pages, the [third-party notices](../notices.md) and the source code. Each opens in
  your browser. If it cannot, the box says "The page could not be opened".
- **Sandbox profile**: LitePack opens ZIP, 7z, RAR and other formats in a sandboxed worker, and Windows keeps one
  profile for it. **Remove the sandbox profile** deletes it; it is made again the next time such an archive is
  opened. The box says "The sandbox profile was removed." or "There was no sandbox profile to remove.". While an
  operation runs it refuses ("cannot be removed while an operation in this window runs"); try again when it has
  finished. If Windows refuses, the box gives the reason.

If the box cannot read its own details, it opens anyway and says so.

{{#include ../footer.md}}
