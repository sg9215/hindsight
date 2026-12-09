# Calibration report

- decided records: **5** (3 confirmed / 2 refuted)
- mean confidence: **0.73**
- actual hit rate: **0.60**
- overconfidence: **+0.13** (positive = decisions are overconfident)
- Brier score: **0.2635** (base-rate baseline 0.2400)
- skill vs base rate: **-0.098** (positive = better than always guessing the base rate)

| confidence band | n | mean confidence | observed hit rate |
|---|---|---|---|
| 05-19% | 0 | - | - |
| 20-39% | 0 | - | - |
| 40-59% | 1 | 0.55 | 1.00 |
| 60-79% | 2 | 0.72 | 0.00 |
| 80-95% | 2 | 0.82 | 1.00 |

| domain | n | mean confidence | hit rate |
|---|---|---|---|
| architecture | 2 | 0.78 | 0.50 |
| database | 1 | 0.85 | 1.00 |
| pricing | 1 | 0.70 | 0.00 |
| process | 1 | 0.55 | 1.00 |

_Brier score: lower is better (0 = perfectly calibrated, 0.25 = a coin flip stated as 50%)._
