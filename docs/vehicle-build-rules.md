# Vehicle build rules

How vehicles are built in VES, learned from the first pilot car. The owner's decisions are marked
(owner). A rule says what a finished vehicle must look like and how to check it. It is not a list of
changes to repeat: a new vehicle that already meets a rule needs no change.

Each rule has an ID that never changes. VES-0038 turns the rules into data that the studio stores,
checks on every build and gives to a connected AI. Until then this page is the only copy, and a
person or an AI has to read it.

## Order of trust

| ID | Rule |
| --- | --- |
| T1 | When sources disagree, use written dimensions first, then the fit between parts, then the front view, then the top view (owner). |
| T2 | The rear view counts like the front view. Where the two disagree, the front view wins. |
| T3 | The side view gives lengths and heights along the car. Check first that it is not drawn tilted: compare the heights of the same points in the front and rear views. |
| T4 | When views disagree about whether a part exists, keep what is mechanically needed and close the gaps it leaves (owner). |
| T5 | What no view shows is built from an assumption, marked, and shown as a quality concern with the drawing beside the model (owner). |
| T6 | The finished model lies within 10 mm of the source that counts under T1 (owner). Places where a drawing lies further off are listed. |

## Depth

| ID | Rule | Check |
| --- | --- | --- |
| D1 | A part further back is not a part higher up. A line that stands higher in the side view needs a second view before it becomes height (owner). | The same feature has the same height in the front, rear and side views. |
| D2 | Ridges and panels need a direction, inward or outward. Read it from shading or a second view. Raised is the default only when nothing shows it (owner). | Every ridge names its source or is listed as assumed. |

## Body and frame

| ID | Rule | Check |
| --- | --- | --- |
| B1 | The front of the fender follows one curve into the nose. Both parts of a joint run in the same line (owner). | No step or kink across the joint; the ridge lines meet. |
| B2 | The frame front joins the inner fender without a gap (owner; 0.5 mm tolerance is proposed). | The parts touch, or the seam has the set width. |
| B3 | The panel below the windshield slopes down to the firewall, short and steep. It never leans out toward the front (owner). | In side view it falls all the way from the glass to the firewall. |
| B4 | The ledge that carries the windshield is narrow, only as wide as the glass seat needs (owner). | Ledge width around the opening. |
| B5 | The front edge of the roof is one even curve. Middle and sides bend the same way (owner). | No change of bending direction along the edge. |
| B6 | The rear deck ends at the base of the rear window. Nothing stands in the trunk opening (owner). | A straight look down through the opening meets only trunk parts. |
| B7 | The pillar between the doors has pressed ridges and no hole that goes through it (owner). | Straight lines through the pillar from the side always meet metal. |
| B8 | Pillar slots and ribs lie where the closed doors hide them. Skin that the doors do not cover stays smooth. | Slots lie inside the door outline. |
| B9 | Rear body and frame meet in an even line above the bumper (owner; 3 mm with 0.5 mm tolerance is proposed). | Seam width along the whole joint. |
| B10 | There is no upper crossbar in front of the engine bay unless the front view shows it (owner). | Front view against the model. |
| B11 | The wheels never touch the arches. Design it that way; if it happens, change the arch (owner). | Clearance with the wheel turned and the suspension pressed in. |
| B12 | Engine bay, trunk, firewall, floor and pillars get their contours, not flat sheets (owner). | Each has its named ridges and pressings. |

## Surfaces and seams

| ID | Rule | Check |
| --- | --- | --- |
| S1 | Seams are 3 mm, door, hood and trunk jambs included. Parts lie close together and stay separate (owner; 0.5 mm tolerance is proposed). | Seam width along the whole edge. |
| S2 | Edges are smooth curves. They never dip in and out, look uneven or look meshy (owner). | No short changes of direction along an edge. |
| S3 | Body creases have a 10 mm radius. Ridges are 25 mm wide and 5 mm high (owner). | Measured on the part. |
| S4 | Sheet metal is 1 mm. Frame parts are thicker (owner; 0.1 mm tolerance is proposed). | Measured on the part. The generator does not reach this yet: it builds the body with a 30 mm wall. |
| S5 | Parts never overlap. Trim the simpler of the two. | Shared volume of every pair is at most 10 mm³, the measuring error where parts touch. |
| S6 | Every part is one valid, closed solid. | CAD kernel check after each step. |
| S7 | Both sides of a seam are flush, with the same height and slope (0.5 mm and 1 degree are proposed). | Step across the seam along its whole length. |
| S8 | A seam is a real gap. The edges turn inward, and what lies behind stays clearly behind the skin (owner). | Depth to the first surface inside the seam, at least 16 mm (proposed). |
| S10 | The outer skin has no hollow that no drawing shows. | Depth below a straight line of 400 mm along connected skin, at most 3 mm (proposed). |

## What the studio may do with a rule

It reports what it finds, with a picture where one helps. It does not reject a design (owner). A
person can accept a deviation for one vehicle; the reason is kept with that vehicle.

## Adding a rule

Add one when the owner corrects something that could happen again on another vehicle. Write what is
right, not what was wrong, give it a new ID and a check, and leave out the vehicle's name and its
drawings: this repository is public.
