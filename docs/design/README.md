# Patient interface

The owner chose A, the folder, with the date slider from B and a small strip of the squares from C. It is built. The
prototypes stay here as the ideas it came from, not as its look, with the fictional demo person. Open a file in a browser. Add `?theme=dark` for dark colors.

| File | The patient sees first | Falls short |
|---|---|---|
| `a-folder.html` | "On Monday you see Dr. Patel", and a folder to fill for that visit | Needs a version for someone with no visit |
| `b-landscape.html` | Their measurements as colored land they drag through by date | Sparse tests make odd shapes |
| `c-quilt.html` | A quilt with a square for each day they recorded something | Rewards recording, which alone changes little |

## How it looks, and why

- The app is the person's folder. Their color is the frame around every page, and the page is a white sheet inside it.
  Nobody opens the wrong record without noticing. The same color, pale, holds what matters on the sheet. Rust and red are
  left for flags.
- One main thing per page, and one filled button. Home leads with the body and what is worth raising, then the visit,
  what is due, earlier flags and conditions.
- What only some people want is folded under its own heading: every change, every part of the body, and most charts of a
  condition. On Home, no flag is
  shown only inside a fold.
- Each kind of record has its own drawn icon, on its folder in All records and beside its page's title.
- A current flag is bold. An earlier one is still there, quieter, with the newest result beside it.
- A filter says what it does in its own words ("Any time", "Search labs") and fills with color while it is in use. Date
  boxes appear only after "Choose dates".
- Every choice changes something. A health insight is a different report for each choice, with flags drawn as everywhere.
- Bright whatever the computer is set to. Dark is a choice at the foot of every page, and the browser remembers it.
- Colors, sizes and spacing are the variables at the top of `web/src/styles.css`. The walkthrough measures the contrast of
  the text on every page, in all six person colors, bright and dark.

## Rules any version keeps

- Hope must be true. Say what changed, what the person did and what comes next. Never say a result is good.
- A source flag stays beside its number, as a shape and a word. Green never means healthy.
- No scores, streaks or guilt. The emergency card is one tap away on every page.

## Evidence

Read as summaries and abstracts, not full papers.

- Home blood pressure readings alone did little (-1.0 mmHg); with close support from a clinician, -6.1
  ([meta-analysis](https://pubmed.ncbi.nlm.nih.gov/28926573/)). So the design leads to the visit, not to more recording.
- Preparing questions before a visit makes people ask more
  ([Cochrane](https://www.cochrane.org/evidence/CD004565_interventions-healthcare-consultations-helping-patients-get-information-they-require)).
  Less worry is not shown.
- Recording progress helps people reach goals ([meta-analysis](https://eprints.whiterose.ac.uk/id/eprint/87431/)).
- Most patients want results at once, and worry is commoner with abnormal ones
  ([survey](https://pubmed.ncbi.nlm.nih.gov/36939703/)).
- Nothing strong was found for any one visual style. Brightness is a matter of taste.

## How a folder is kept

There is no table for it. What is packed and asked is a reminder due on the day of the visit (`visit_services.py`):

- A sheet in the folder: type "Appointment prep", title "In the folder: ...", status Completed.
- A question: type "Question for a visit", status Upcoming until it is answered.

If a visit moves, its folder moves with it. If it is canceled, its questions go to the next visit. Two visits on one day
share their preparation until a reminder can point to a visit, which needs a new column.

No real patient, screen reader, Safari or Firefox has tried any of this. The order on Home is the same for everyone;
changing it for each person is a possible next step.
