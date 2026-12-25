# ADR-013: A generated model as a shape guide

Status: **provisional**. The owner agreed to a test on 25 December 2026. Nothing of it is built or accepted.
No other decision depends on this one.

## Purpose

Flat drawings do not show every depth and curve. A generated high-poly model, for example from Rodin,
may supply them as a guide. It is never the finished vehicle and never becomes part of one.

## Decision to be tested

- The app scales the guide to the written dimensions and measures its fit to each drawing.
- The app builds its own surfaces and cuts doors, hood and trunk lid as separate parts.
- The order of sources does not change: written dimensions, fit between parts, front view, other views.
  The guide comes last and is used only where the others say nothing. Where it contradicts them, the
  place is marked and the guide is not followed.
- The heavy model is never reduced. A new light mesh is made from the app's own surfaces at a chosen polygon
  count, with fine detail in a normal map. Its distance from the full shape is measured; the limit is 10 mm.

## Test

After the ninth combined run, one pilot car: one body from drawings alone and one with the guide, both measured
against the same drawings. The owner decides from numbers and pictures. If the guide does not clearly win, it
is dropped. Spending generation credits needs the owner's approval first.

## Rollback

1. The guide is a setting for each project and is off at first. Switched off, the app builds the same geometry
   and the same reports as without the feature. A test must prove that; time stamps in files do not count.
2. The code stays in its own module on its own branch and does not enter `main` before the owner accepts it.
   The trial uses an installer of its own, clearly named as a trial.
3. The trial runs on a copy of the data: `ves backup`, then `ves restore` into a new folder that only the
   trial uses. The owner's real data is never opened by the trial and stays as it is.
4. The setting and the guide are kept in a store of their own beside the project. Every build that used a
   guide names it by its digest. A build belongs to a revision and does not make a new one.
5. If it is dropped, the branch is not merged. The folder of the trial, guide files included, is deleted after the
   owner agrees, and this record is marked as withdrawn with the date and the reason. No other record needs a change.

If the guide is accepted later, two things are still missing in the app and belong to that work: it cannot delete
stored files of finished builds, and it makes no backup by itself. Old backups keep a deleted guide.
