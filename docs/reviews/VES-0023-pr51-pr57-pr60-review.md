# Review of PR 51, PR 57 and PR 60: exported shapes in the desktop view

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. No pull request was edited.

Reviewed: VES-0032. PR 51 was tested at `c575a00d6a624215432bf1578f196ce44951d1e8`; its final head
`d21bc791035020c40f62ace52bc9b4b46da7314b` changes only one browser test and a checkpoint. PR 57 was tested at
`44a7420276204af78f95de8aa7fe9d2dd147711e` and PR 60 at `2c05bf19dd118eabcae68f93863aaf17a069e385`.

**Verdict: all pass.** D51-1 is fixed in PR 57. D51-2, low, was half closed there and is closed in PR 60 (D57-1).

## What was checked

- 26 unit tests and 26 browser tests pass for each, one of them with a real Blender export.
- 21 synthetic files were opened in the browser with PR 57. The window never went blank.
- Refused with a clear reason: files cut in half or in the header, links, images, missing IDs, lines instead of faces,
  an unknown extension, a billion points, and pieces that do not fit together.
- A file of 16 MiB with 460,000 triangles is shown in about 4 s.
- Shown although damaged: changed bytes and points that are not numbers. The service's digest check stops such files before.

## D51-1, low, fixed: a blank window

A file in which the pieces of one part carry different data blanked the whole window. It is now refused, and the view falls
back to the placeholders if drawing ever fails.

## D57-1, low, fixed in PR 60: a link in a later JSON chunk was requested

The link check reads the first chunk of the file. The loader uses the last chunk of type JSON. A forged file with a second JSON
chunk was refused in the end, but the page had already requested the link. This was seen in the browser version. It needs a
forged file in the store. The content policy of the desktop shell should block other hosts; that was not tested.
With PR 60 the same files cause no request. Good files, also one of 16 MiB, still open.
