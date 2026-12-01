# Using HealthOps records and evidence

Source: HealthOps connector and daily-summary definitions, new-agent-workflow (December 2026).

## Why does Fitbit show a heart rate that is missing here?
The Google Health connector imports Fitbit-platform records, including resting heart rate and HRV RMSSD. It does not import continuous Fitbit heart rate samples. Apple Health can supply heart rate samples and HRV SDNN. A device measuring a metric does not guarantee a matching record in HealthOps. Check data availability for your selected source and dates.

## Which source contributed this value?
A source is an import channel. Keep Apple Health and Google Health separate when checking a daily value. Refer to channels-and-hrv for the distinction between SDNN and RMSSD. Use the daily evidence table to inspect the date, unit and aggregation used for your answer.

## What does a gap in my chart mean?
A missing day has no usable plotted value. The evidence table distinguishes missing records from records whose value cannot be used. A recorded zero is a value. Daily calculations use the request's local timezone; sleep intervals are assigned to the date on which they start. See statistical-definitions and warnings-glossary for details.

## How do I compare periods or devices?
Ask for the same metric over two named periods to see their coverage and change. Device reconciliation instead compares readings for one day against a model estimate. See reconciliation for supported metrics and interpretation of model intervals.
