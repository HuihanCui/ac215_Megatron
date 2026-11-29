# Checks of synthetic-v0.3

Built from commit `7c90039`.

## Cohort

| Group | Users |
|---|---|
| apple_watch_only | 20000 |
| fitbit_only | 20000 |
| paired | 10000 |
| excluded (no valid schedule) | 0 |

## Schedule diversity (LLM events)

| Statistic | Value |
|---|---|
| users with a schedule | 50000 |
| users without events | 0 |
| events in total | 481571 |
| events per user (mean) | 9.63 |
| events per user (min / p10 / median / p90 / max) | 5 / 7.0 / 10.0 / 13.0 / 15 |
| distinct event names | 11 |
| share of events using a template name | 1.0 |
| mean duration (days) | 2.41 |

Most frequent event names (top 15):

| Name | Events |
|---|---|
| late_night_travel | 74353 |
| mild_illness | 72920 |
| poor_sleep_night | 71234 |
| high_stress_workday | 65845 |
| moderate_workout | 63827 |
| rest_day | 53955 |
| hard_workout | 44181 |
| exam_week | 35252 |
| recurrent_urinary_tract_infection | 2 |
| acute_bronchitis_symptom_worsening | 1 |
| viral_sinusitis | 1 |

## Context distribution (share of user-days)

| Context | Share |
|---|---|
| user-days | 2995244 |
| days inside an event | 0.3867 |
| stress = low | 0.6764 |
| stress = high | 0.1754 |
| stress = medium | 0.1482 |
| workout = none | 0.8299 |
| workout = moderate | 0.0728 |
| workout = rest | 0.055 |
| workout = hard | 0.0423 |
| travel | 0.0478 |
| illness | 0.0686 |
| subjective fatigue (mean, 0-10) | 4.329 |

## Missingness

healthkit: 30000 users, 1797310 user-days

| Metric | Share of days without a value |
|---|---|
| exercise_duration | 0.4785 |
| heart_rate | 0.0209 |
| hrv_sdnn | 0.325 |
| resting_heart_rate | 0.123 |
| sleep_duration | 0.1818 |
| steps | 0.0327 |

| Mechanism | Events per 1000 user-days | Events per user | synthetic-v0.2 events per user |
|---|---|---|---|
| battery_depletion | 49.63 | 2.973 | 2.996 |
| metric_dropout | 184.95 | 11.081 | 11.052 |
| multi_day_gap | 28.96 | 1.735 | 1.721 |
| not_worn_day | 29.94 | 1.793 | 1.812 |
| overnight_not_worn | 99.55 | 5.964 | 5.947 |
| sync_failure | 19.83 | 1.188 | 1.179 |

google_health: 30000 users, 1795959 user-days

| Metric | Share of days without a value |
|---|---|
| exercise_duration | 0.0874 |
| heart_rate | 0.0874 |
| hrv_rmssd | 0.4138 |
| resting_heart_rate | 0.133 |
| sleep_duration | 0.3914 |
| steps | 0.0874 |

| Mechanism | Events per 1000 user-days | Events per user | synthetic-v0.2 events per user |
|---|---|---|---|
| battery_depletion | 20.08 | 1.202 | 1.249 |
| metric_dropout | 136.92 | 8.197 | 8.217 |
| multi_day_gap | 57.65 | 3.451 | 3.391 |
| not_worn_day | 12.15 | 0.728 | 0.729 |
| overnight_not_worn | 231.74 | 13.873 | 13.693 |
| sync_failure | 19.83 | 1.187 | 1.157 |

## Device bias

| Provider/metric | Mean applied bias | synthetic-v0.2 |
|---|---|---|
| google_health/resting_heart_rate | -1.9988 | -1.9376 |
| google_health/sleep_duration | 11.7749 | 13.0544 |
| google_health/steps | 0.0517 | 0.0521 |
| healthkit/resting_heart_rate | -0.9981 | -1.0219 |
| healthkit/sleep_duration | 21.7558 | 22.692 |
| healthkit/steps | -0.0259 | -0.0256 |

Fitbit resting heart rate: observation - latent - recorded bias over 1557117 matched days: mean 0.0006 bpm, SD 0.9993 bpm (expected: zero mean, the configured noise SD).
