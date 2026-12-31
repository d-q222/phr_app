# Patient interface: three directions

The present interface is correct but bleak. These are clickable prototypes of brighter, more hopeful ones, with the
fictional demo person. Open a file in a browser. Add `?theme=dark` for dark colors.

| File | The patient sees first | Falls short |
|---|---|---|
| `a-folder.html` | "On Monday you see Dr. Patel", and a folder to fill for that visit | Needs a version for someone with no visit |
| `b-landscape.html` | Their measurements as colored land they drag through by date | Sparse tests make odd shapes |
| `c-quilt.html` | A quilt with a square for each day they recorded something | Rewards recording, which alone changes little |

**Recommended: A**, with the date slider from B for tests with four or more results, and the squares from C as a small
strip. The owner has not chosen yet.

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

## Build order for A, with no new tables

1. Colors, dark mode, and flag shapes beside flag words. Charts stop drawing Normal in green.
2. An emergency card button on every page. Four main pages: Home, Results, Medicines, Visits. The rest go under
   "All records".
3. Home: the next visit, what is still to do, and flags, with a version for no visit.
4. Results: one test at a time, "12 lower than on November 24", tap a point.
5. Visits: questions and the folder, saved as reminders of type "Appointment prep".
6. Medicines, then the slider and the strip.

Two visits on one day would share their preparation until a reminder can point to a visit, which needs a new column.
No real patient, screen reader, Safari or Firefox has tried any of this.
