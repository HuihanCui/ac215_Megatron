# Reconciliation model: estimates and limitations

Source: docs/reconciliation.md and src/api-service/healthops/tools/reconcile.py.
Licence: same as the repository.

## Reconciliation model limitations
The reconciliation model was trained on synthetic data and has not been clinically validated.
Its estimates are not ground truth, so being closer to an estimate does not prove device
accuracy. Prediction intervals do not guarantee coverage for real users. Missing context and
differences between training and serving can affect its estimates.

## Device accuracy and distance from the estimate
Reconciliation compares recorded channels with a synthetic-trained model estimate. A channel
closer to that estimate is not proven more accurate: the estimate is not a ground-truth
measurement, and the model has not been clinically validated. HealthOps compares data channels,
which may contain several physical devices; it does not establish a device accuracy ranking.

## Prediction interval and real-world coverage
The lower and upper quantiles, q05 and q95, form a nominal 90% prediction interval. This is a
model uncertainty interval, not a guarantee of 90% coverage for real users. Synthetic training
or evaluation coverage does not establish calibration on real health records.

## Wide intervals and sparse history
A wide interval indicates uncertainty in the model estimate. Short or sparse history and a
single available channel also require a reliability warning. The actual reason attached to a
person's result must come from that result's warning codes; this documentation cannot determine
which warning applies to a particular day.

## Default inputs and missing context
Stress, workout, travel, illness and fatigue were used in training but are not collected by the
current app for this model. Serving uses generator defaults and emits context_defaulted. These
defaults are not observations or inferred facts about the user.

## Sleep alignment differs between training and serving
Training groups sleep by a latent bedtime that the application cannot observe. Serving reuses
the API's grouping by local start date and emits sleep_alignment_differs when sleep features
are present. This difference can affect all three model outputs, not only sleep duration.

## Missing readings and estimates
If the selected metric has no usable reading on the requested date, the model returns no
estimate or channel attribution for that date. Earlier history does not create a missing
measurement. A single available channel cannot support attribution between two channels.

## Supported scope
Reconciliation accepts one date and one metric: sleep duration, steps or resting heart rate.
It uses the trained history window, currently 14 days. It does not provide HRV reconciliation,
future forecasts, month-long reconciliation, medical diagnosis or treatment recommendations.
