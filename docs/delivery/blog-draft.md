# HealthOps and the Workout That Never Happened

*What four words in Spanish taught us about building an AI assistant for wearable data.*

Unpublished draft for team review · December 12, 2026. Confirm the proposed byline and model credit together. Huihan and Helena can expand “When two devices disagree” before publication. Use the title and subtitle above and the story below the divider.

---

**By Zhentian Wu, Huihan Cui, and Helena Li**

*We used AI to help draft this article.*

“Ayer no hice sentadillas.”

“I didn’t do squats yesterday.”

We sent those [four Spanish words](https://github.com/HuihanCui/ac215_Megatron/blob/main/src/api-service/eval/assistant_multilingual_journeys.synthetic.jsonl#L11) to HealthOps. One AI model we tested logged a squat workout anyway.

The account was fictional. But imagine asking the same assistant a week later, “How did I sleep after leg day?” It could look up the right amount of sleep for the wrong night and give you a convincing answer about a workout you never did.

## What your watch can’t tell you

Your watch has a sleep chart. Your workout is buried in a note on your phone. To see how you slept after leg day, you have to find the date, switch apps, scroll back, then figure out what counts as a typical night.

We built **HealthOps** for Harvard’s AC215 course so you could ask that question in your own words. Our public demo pairs simulated Apple Health and Google Health records with a journal you can edit. You can try it without connecting a watch or sharing personal health data.

In one message, we told HealthOps we’d trained legs, had chicken salad for lunch, and eaten Hainanese chicken rice for dinner. It saved three entries under the same date and gave us an Undo button.

![The full HealthOps journal shows the navigation menu, two centered body maps with legs highlighted, and three entries for December 2. A tooltip lists chicken salad and Hainanese chicken rice.](assets/workouts-and-meals.png)

*The body map shows leg day. Hover over the stomach to see both meals.*

## Should the assistant write anything down?

“I trained legs yesterday” and “When did I last train legs?” mention the same activity. Only one should change your journal.

Gemini, the language model in our demo, picks a tool based on what it thinks you mean. One tool saves an entry. Another finds workouts you’ve already logged. A mistake here can change the records behind future answers.

![The assistant routes a message to journal operations, calculations or multi-step analysis. Each route returns a receipt, source data or findings.](assets/assistant-workflow.png)

*The “Intent Router” sends a workout entry along the top row.*

Say you ask about last week. HealthOps finds leg day in your journal and looks up that night’s sleep. Our code compares it with your average for the 14 nights before last week.

Suppose you left your watch charging overnight. Counting that gap as zero hours of sleep would drag down your average. HealthOps uses only nights with readings and tells you how many it found.

## When two devices disagree

*Reconciliation model by Huihan Cui and Helena Li.*

On one simulated day, Apple Health counted **6,417 steps** and Google Health counted **6,610**. With a gap of 193 steps, which would you trust?

Our model, trained on simulated data, used two weeks of readings to estimate **6,537 steps**. Google came closer to that estimate. We’d need an independent count to know which device came closer to the truth.

![The expanded evidence card for December 1 shows both step counts, an estimate of 6,537 and a range from 5,910 to 7,462 steps.](../screenshots/web-demo/vertex-reconciliation.png)

*“Evidence and sources” shows both readings and the model’s range of 5,910 to 7,462 steps.*

## How we caught the extra workout

Our test compared the journal before and after the Spanish message. **The journal had to stay untouched.** That check caught the extra workout without anyone reading the reply.

We [compared three language models](https://github.com/HuihanCui/ac215_Megatron/blob/main/docs/evidence/model-comparison-20261206.md) on 133 simulated scenarios. Gemini 3.5 Flash-Lite, the model we deployed, passed **128 of 133**, including all 18 multilingual journal scenarios. In four of the five failures, a search turned up no source to cite. In the fifth, the assistant drew the wrong conclusion from the data.

We rerun the tests before each release. If a previously passing multilingual journal test fails, the update stops. Once the new version goes live, we send a question through the public site. If the answer or its evidence is missing, the system restores the previous version.

[Try the demo](https://8-232-168-238.sslip.io/) with a fictional example. Type “Yesterday I did bench presses.” Then try “I didn’t do squats yesterday.” Open **Workouts & meals** and look at yesterday’s date.

Only the bench presses belong there.
