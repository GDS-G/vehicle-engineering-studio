# Review of PR 163: slight edges are refused, and recess rounds in both orders

Task VES-0023, independent Claude review. PR 163 (VES-0022), head `92de8f36dafbe0f4a9341316e52155f37fedc63e`, base `claude/cad/parent` at `d4d3e7f`.
The reviewer shares a model with the author. Owner acceptance is open. All parts are invented.

**Verdict at the first head: not passed** because of K163-1. **At `ef820ef`: PASS** once CI is green.

**Findings**

- **K163-1 (medium):** perfectly smooth edges are refused too, with "bends by only 0.0 degrees". Examples are the seam of a cylinder and the line where
  an earlier round meets a flat side. Nothing needs rounding there, and the same recipes gave the right part before. A region cannot leave out such a
  line if it lies among the wanted edges, so the advice in the message does not help.
- **K163-2 (low):** the kernel also leaves out edges for other reasons. The message is then wrong, such as "bends by only 106.6 degrees" for a recess
  in a skin that slants by 50 degrees. Before, it said that the foot radius does not fit.
- **K163-3 (low):** for an outline with sharp corners in a slanted skin, the refusal names a depth of 11.9 mm, but 12, 20 and 40 mm are refused with
  the same words.

**What held**

- The kernel's limit lies between 5.70 and 5.75 degrees, for fillet and chamfer and for sizes 2 and 20 mm. No edge above it was refused as slight on
  the prisms, and edges that bend by 2 degrees at one end and 20 at the other are rounded.
- With rounded outlines and upright walls the named depth is right on slants of 5 to 20 degrees: 0.06 mm more works, 7% less does not. With leaning
  walls it is a little more than needed.
- The author gave a good reason for the open remark on PR 151 about clear rays. It is settled.

**Not covered:** real drawings. 290 CAD tests pass here.

## Retest at `ef820efc9175a03bfea25452755a19f9a5d55473`

**PASS** once CI is green. K163-1, K163-2 and K163-3 are closed.

- The cylinder with its seam and the box with an earlier round have the same volumes as before the change, for fillet and chamfer.
- Edges that bend by 0.2 and 0.45 degrees are left alone. From 0.55 to 5.7 degrees they are refused, and at 5.75 degrees they are rounded. A selection of
  smooth edges only is refused with a clear message.
- The recess in the skin of 50 degrees is refused as not fitting again. For the outline with sharp corners the message now asks for a radius at the
  corners, and no longer for more depth.
- 294 CAD tests pass here.
