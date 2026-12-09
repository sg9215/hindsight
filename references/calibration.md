# Calibration: reading the report honestly

## What gets scored

Only records that have both a numeric `confidence` and a terminal verdict
(latest review is `confirmed` or `refuted`) count. `inconclusive`,
`abandoned`, proposed and rejected records are excluded. Superseded records
with terminal verdicts DO count - the decision was real while it governed,
and its outcome is evidence about the judgment, not just the plan.

- `outcome` = 1 for `confirmed`, 0 for `refuted`
- `confidence` = the number recorded at accept time, never editable

## The statistics

- **hit rate** = share of decisions whose expected outcome was observed.
- **mean confidence** = what the journal claimed.
- **overconfidence** = mean confidence - hit rate. Positive means the
  journal's authors believed themselves more than the results justified.
  This is the single most useful number in the report.
- **Brier score** = mean of `(confidence - outcome)^2`. Lower is better.
  0 = perfectly calibrated; 0.25 = the score of always saying 0.5.
- **Brier base rate** = the score of the dumbest honest predictor (always
  predicting the observed base rate). **skill vs base rate** = 1 - Brier /
  Brier_base: positive means the confidences carry information, negative
  means a coin with the right bias would have scored better.
- **confidence bands** group decisions into 05-19%, 20-39%, 40-59%, 60-79%,
  80-95% buckets with observed hit rate per band. A calibrated journal's
  70-79% band hits about 3 times out of 4; an overconfident one hits 50%.

## Withheld below N = 5

With fewer than 5 decided records the engine prints the raw rows and
refuses to compute statistics. Percentages from tiny samples are noise
dressed as insight; a journal that misreports its own honesty would be a
bad joke. Collect decisions, then read numbers.

## How to use it

1. Run `calibrate` after every batch of reviews.
2. If overconfidence is positive and persistent, discount future
   confidences accordingly (the report is telling you the authors - human
   or agent - are systematically sure of themselves).
3. Use the domain table to find where judgment is weakest; that is where
   the next decision deserves a devil's advocate.
4. Remember what this is NOT: not a forecast leaderboard, not a ranking of
   people. It measures statements against outcomes, nothing else.

## Worked example

Five decided records, confidences 0.85, 0.70, 0.75, 0.80, 0.55; verdicts
confirmed, refuted, refuted, confirmed, confirmed (3 hits, hit rate 0.60).

- mean confidence = 0.73, hit rate = 0.60, overconfidence = +0.13
- Brier = (0.0225 + 0.49 + 0.5625 + 0.04 + 0.2025) / 5 = 0.2635
- base rate 0.60 -> Brier_base = 0.24, skill = 1 - 0.2635/0.24 = -0.098

Read: slightly overconfident, and the stated confidences were (this once)
worse than just guessing the base rate. With N = 5 that is one unlucky
quarter, not a verdict - which is exactly why small samples are labeled.
