# Review of PR 229: what the MCP server tells an AI client

Task VES-0023, independent Claude review. PR 229, head `9450d1912f62d7675c8ff3f0c8debee4d7628d2b`, base `fcca223`.
The reviewer shares a model with the author. Owner acceptance is open. All data is invented.

**Verdict: PASS** once CI is green, with three low findings.

**Findings**, reproduced

- **J229-1, low: a refusal that is not about the request reads as if it were.** When the stored project does not fit the contract but its digest is
  right, as after a newer version of the app has written it, a correct command is answered with "submit_command: name: Field required". Before, the
  message named the model. Remedy: shorten only errors of the tool's own arguments, and say of others that the stored data cannot be read.
- **J229-2, low: an operation that is a list** is answered with "unhashable type: 'list'". Before, it was a normal refusal.
- **J229-3, low: the long list of all operations still comes** when the command arrives as JSON text or without an operation. That is not new.
- Small: with wrong arguments and a wrong revision only the arguments are named.
- Small: "or the drawing counts as unused" is not quite true, because one that is placed in a view counts as placed. "desktop_viewport: M07 not
  implemented" is older than this change and wrong by now.

**What held**

- About 25 refusals by hand name the right field and repeat no input. 21 adapter tests pass on Linux.
- The order of steps, the frame and the meaning of a finished job in the introduction agree with the source.
- The list of capabilities is 5.7 kB, and 31.8 kB when the recipe schema is asked for.

**Not covered**

- Windows, and a real AI client that works from this introduction.
