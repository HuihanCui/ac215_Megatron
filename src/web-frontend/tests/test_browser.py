"""UI contracts plus real browser -> gateway -> API -> PostgreSQL journeys.

Only the test API replaces the LLM; browser routes are not mocked in the journey tests.
Other cases deliberately mock edge responses to verify UI failure handling deterministically.
"""

import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser
BASE = os.getenv("HEALTHOPS_WEB_TEST_URL", "http://127.0.0.1:3001")
STATE = Path(os.getenv("HEALTHOPS_WEB_TEST_STATE", "../api-service/.local/browser-tests"))


@pytest.fixture(autouse=True)
def require_browser_stack():
    if os.getenv("HEALTHOPS_WEB_BROWSER_TESTS") != "1":
        pytest.skip("Set HEALTHOPS_WEB_BROWSER_TESTS=1 with the isolated browser fixture running.")


def connect(page):
    from playwright.sync_api import expect

    page.goto(BASE)
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(8)


def screenshot(page, name):
    # Only synthetic, connected states; never capture the credential form with a token.
    folder = Path(".local/browser-artifacts")
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}.png"), full_page=True)


def test_local_demo_opens_automatically_without_an_account_page(page):
    from playwright.sync_api import expect

    page.goto(BASE)
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(8)
    expect(page.locator("#token, #account-page")).to_have_count(0)
    expect(page.get_by_role("link", name="Account", exact=True)).to_have_count(0)
    assert (
        page.evaluate("Object.keys(localStorage).length + Object.keys(sessionStorage).length") == 0
    )


def test_changing_window_removes_stale_interactive_values_while_loading(page):
    from playwright.sync_api import expect

    connect(page)
    page.locator(".metric-card").first.get_by_text("View daily values").click()
    expect(page.locator(".metric-card").first.locator("details")).to_have_attribute("open", "")
    held = []
    page.route("**/api/v1/tools/daily-summary?metric=steps&**", lambda route: held.append(route))
    page.get_by_role("button", name="7 days", exact=True).click()
    expect(page.locator("#date-context")).to_contain_text("2026-11-18")
    expect(page.locator("#charts")).to_have_attribute("aria-busy", "true")
    expect(page.locator(".metric-card")).to_have_count(0)
    expect(page.locator("#overview-progress")).to_have_text("Loading daily values…")
    assert len(held) == 1
    held[0].continue_()
    expect(page.locator("#charts")).to_have_attribute("aria-busy", "false")
    expect(page.locator(".metric-card")).to_have_count(8)
    page.locator(".metric-card").first.get_by_text("View daily values").click()
    expect(
        page.locator(".metric-card").first.get_by_role("cell", name="No data", exact=True)
    ).to_have_count(3)


def test_browser_real_api_journey_and_clarification(page):
    from playwright.sync_api import expect

    connect(page)
    screenshot(page, "overview")
    page.get_by_role("button", name="7 days", exact=True).click()
    expect(page.locator("#date-context")).to_contain_text("2026-11-18")
    page.locator(".metric-card").first.get_by_text("View daily values").click()
    expect(
        page.locator(".metric-card").first.get_by_role("cell", name="0 steps", exact=True)
    ).to_have_count(2)
    expect(
        page.locator(".metric-card").first.get_by_role("cell", name="No data", exact=True)
    ).to_have_count(3)
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Data source", exact=True).select_option("google_health")
    page.get_by_label("Ask a question or add a detail").fill(
        "Show my steps from 2026-11-18 to 2026-11-24."
    )
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-meta").last).to_have_text(
        "Explanation checked against the evidence cards"
    )
    page.get_by_text("Evidence and sources (1)", exact=True).click()
    expect(page.locator('.evidence-card[data-kind="daily_table"]')).to_be_visible()
    page.get_by_text("Request timing", exact=True).last.click()
    timing = page.locator(".request-timing").last
    expect(timing).to_contain_text("API processing:")
    expect(timing).to_contain_text("Client request + decode:")
    expect(timing).to_contain_text("tool execution")
    expect(timing).to_contain_text("web_identity;dur=")
    screenshot(page, "answer-evidence")
    page.get_by_role("button", name="New question", exact=True).click()
    page.get_by_label("Ask a question or add a detail").fill("How am I doing lately?")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.get_by_role("heading", name="Let’s make it specific")).to_be_visible()
    expect(page.get_by_role("button", name="Confirm scope")).to_be_disabled()
    page.get_by_text("Request timing", exact=True).last.click()
    expect(page.locator(".request-timing").last).to_contain_text("router")
    screenshot(page, "clarification")
    page.get_by_role("textbox", name="Your dates, metric, or correction").fill(
        "steps from 2026-11-18 to 2026-11-24"
    )
    page.get_by_role("button", name="Confirm scope").click()
    expect(page.locator(".clarification")).to_have_count(0)
    expect(page.locator(".completed-clarification")).not_to_have_attribute("open", "")
    expect(page.get_by_text("Submitted scope", exact=True)).to_be_visible()
    expect(page.locator(".answer-meta")).to_have_count(2)
    expect(page.locator(".answer-meta").last).to_have_text(
        "Explanation checked against the evidence cards"
    )
    page.get_by_role("button", name="Clear chat", exact=True).click()
    expect(page.locator("#turns")).to_be_empty()
    expect(page.locator(".metric-card")).to_have_count(8)
    expect(page.get_by_role("button", name="Send question", exact=True)).to_be_enabled()


def test_google_health_hrv_comparison_uses_recorded_daily_summaries(page):
    """The fixture has vendor RMSSD summaries, no point samples and missing days."""
    from playwright.sync_api import expect

    page.goto(BASE + "/#ask")
    page.get_by_label("Data source", exact=True).select_option("google_health")
    page.get_by_label("Ask a question or add a detail").fill(
        "Compare my HRV RMSSD from 2026-11-18 to 2026-11-24 against 2026-11-11 to 2026-11-17."
    )
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_contain_text("28.1 ms versus 25.5 ms")
    page.get_by_text("Evidence and sources (1)", exact=True).click()
    card = page.locator('.evidence-card[data-kind="comparison"]')
    expect(card).to_contain_text("Google Health")
    expect(card).to_contain_text("vendor daily summaries")
    expect(card).to_contain_text("Coverage counts the days used in each average.")
    for label, period, value, coverage in [
        ("Baseline", "2026-11-11 to 2026-11-17", "25.5 ms", "5 / 7 days"),
        ("Current", "2026-11-18 to 2026-11-24", "28.1 ms", "6 / 7 days"),
    ]:
        row = card.get_by_role("row").filter(has_text=label)
        expect(row.get_by_role("cell")).to_have_text([label, period, value, coverage])
    expect(card).to_contain_text("Difference: 2.59 ms (higher)")


def log_workout_and_meal(page, question="Today I did bench press and I ate noodles."):
    from playwright.sync_api import expect

    page.goto(BASE + "/#ask")
    page.get_by_label("Ask a question or add a detail").fill(question)
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_contain_text("Saved")
    expect(page.get_by_role("button", name="Undo", exact=True)).to_be_visible()


def test_edit_and_delete_individual_journal_entries_after_reload(page):
    """One Assistant submission yields two independently editable, persistent rows."""
    from playwright.sync_api import expect

    log_workout_and_meal(page)
    page.reload()
    expect(page.locator("#turns")).to_be_empty()
    page.get_by_role("link", name="Workouts & meals", exact=True).click()
    entries = page.locator("#jentries li")
    meal = entries.filter(has_text="noodles")
    bench = entries.filter(has_text="bench press")
    squat = entries.filter(has_text="Squats 3x8")
    dialog = page.get_by_role("dialog")
    chest = page.locator('#jfront .logged[data-region="chest"]')
    quads = page.locator('#jfront .logged[data-region="quads"]')
    glutes = page.locator('#jback .logged[data-region="glutes"]')
    stomach = page.locator('#jfront .logged[data-region="digestive"]')
    expect(entries).to_have_count(2)
    expect(meal).to_be_visible()
    expect(chest).to_have_count(2)
    expect(stomach).to_be_visible()
    expect(quads).to_have_count(0)

    bench.get_by_role("button", name="Edit").click()
    expect(dialog.get_by_label("Date")).to_have_value(page.locator("#jday").input_value())
    activity = dialog.get_by_label("Activity")
    expect(activity).to_have_value("bench_press")
    activity.select_option("squat")
    expect(dialog.get_by_label("Note")).to_have_value("Squat")
    dialog.get_by_label("Note").fill("Squats 3x8")
    dialog.get_by_label("Duration").fill("15 minutes")
    dialog.get_by_role("button", name="Save changes").click()
    expect(squat).to_contain_text("15 minutes")
    expect(bench).to_have_count(0)
    expect(meal).to_be_visible()
    expect(chest).to_have_count(0)
    expect(quads).to_have_count(2)
    expect(glutes).to_have_count(2)
    page.reload()
    expect(squat).to_contain_text("15 minutes")
    expect(quads).to_have_count(2)
    squat.get_by_role("button", name="Edit").click()
    activity.select_option("plank")
    expect(dialog.get_by_label("Note")).to_have_value("Squats 3x8")
    dialog.get_by_role("button", name="Cancel").click()

    squat.get_by_role("button", name="Delete").click()
    dialog.get_by_role("button", name="Cancel").click()
    expect(squat).to_be_visible()
    squat.get_by_role("button", name="Delete").click()
    dialog.get_by_role("button", name="Delete entry").click()
    expect(entries).to_have_count(1)
    expect(meal).to_be_visible()
    expect(quads).to_have_count(0)
    expect(glutes).to_have_count(0)
    page.reload()
    expect(meal).to_be_visible()
    expect(entries).to_have_count(1)
    expect(stomach).to_be_visible()
    expect(page.locator(".body-stage .logged")).to_have_count(1)

    meal.get_by_role("button", name="Edit").click()
    expect(dialog.get_by_label("Note")).to_have_value("noodles")
    expect(activity).not_to_be_visible()
    expect(dialog.get_by_label("Duration")).not_to_be_visible()
    dialog.get_by_label("Note").fill("rice and vegetables")
    dialog.get_by_role("button", name="Save changes").click()
    edited_meal = entries.filter(has_text="rice and vegetables")
    expect(edited_meal).to_be_visible()
    page.reload()
    edited_meal.get_by_role("button", name="Delete").click()
    dialog.get_by_role("button", name="Delete entry").click()
    expect(page.locator("#jstatus")).to_have_text("0 entries")
    page.reload()
    expect(page.locator("#jstatus")).to_have_text("0 entries")
    expect(entries).to_have_count(0)
    expect(page.locator(".body-stage .logged")).to_have_count(0)
    expect(page.locator("#jweek .has-entry[aria-pressed=true]")).to_have_count(0)


def remove_workout_and_meal(page):
    """The local test server shares one synthetic account across browser contexts."""
    from playwright.sync_api import expect

    entries = page.locator("#jentries li")
    for label in ("Workout", "Meal"):
        entry = entries.filter(has_text=label)
        entry.get_by_role("button", name="Delete").click()
        page.get_by_role("dialog").get_by_role("button", name="Delete entry").click()
        expect(entry).to_have_count(0)
    expect(page.locator("#jstatus")).to_have_text("0 entries")


def test_workout_note_edits_update_title_and_body_map_together(page):
    """Repeatedly correct one workout without touching Activity or the meal."""
    from playwright.sync_api import expect

    log_workout_and_meal(page, "Yesterday I trained legs and I ate noodles.")
    page.locator(".answer a[href='#journal']").click()
    entries = page.locator("#jentries li")
    workout = entries.filter(has_text="Workout")
    dialog = page.get_by_role("dialog")
    note = dialog.get_by_label("Note")
    save = dialog.get_by_role("button", name="Save changes")

    def check_workout(title, *regions):
        expect(workout.locator("strong")).to_have_text(f"Workout · {title}")
        expect(entries).to_have_count(2)
        expect(entries.filter(has_text="noodles")).to_be_visible()
        # Check the entire set so a highlight left over from an earlier edit also fails.
        active = page.locator(".body-stage .logged").all()
        assert {path.get_attribute("data-region") for path in active} == {"digestive", *regions}

    check_workout("Leg training", "quads", "glutes", "hamstrings", "gastrocnemius", "soleus")
    day = page.locator("#jday").input_value()
    # Replacing just the note must switch both the title and all active regions.
    workout.get_by_role("button", name="Edit").click()
    note.fill("train back")
    save.click()
    check_workout("Back training", "lats", "traps", "lower_back")
    # A subsequent change via the dropdown can replace that simple label, too.
    workout.get_by_role("button", name="Edit").click()
    dialog.get_by_label("Activity").select_option("leg_training")
    expect(note).to_have_value("Leg training")
    save.click()
    check_workout("Leg training", "quads", "glutes", "hamstrings", "gastrocnemius", "soleus")
    for text, title, regions in [
        ("trained chest", "Chest training", ("chest",)),
        ("trained back", "Back training", ("lats", "traps", "lower_back")),
        ("trained shoulder", "Shoulder training", ("shoulders",)),
        ("three squats", "Squat", ("quads", "glutes")),
        ("push-ups", "Push-up", ("chest", "triceps")),
        ("pull-ups", "Pull-up", ("lats", "biceps")),
    ]:
        workout.get_by_role("button", name="Edit").click()
        note.fill(text)
        save.click()
        expect(workout.get_by_text(text, exact=True)).to_be_visible()
        check_workout(title, *regions)
        if text in {"trained chest", "trained back", "trained shoulder"}:
            screenshot(page, text.replace(" ", "-"))

    page.reload()
    expect(page.locator("#jweek button")).to_have_count(7)
    page.locator("#jday").fill(day)
    check_workout("Pull-up", "lats", "biceps")
    workout.get_by_role("button", name="Edit").click()
    expect(note).to_have_value("pull-ups")
    activity = dialog.get_by_label("Activity")
    expect(activity.locator("option:checked")).to_have_text("Pull-up")
    activity.select_option(label="Plank")
    expect(note).to_have_value("Plank")
    save.click()
    check_workout("Plank", "core")
    remove_workout_and_meal(page)


def test_workout_unrecognized_note_and_manual_selection(page):
    """A replacement note must not silently keep the old exercise."""
    from playwright.sync_api import expect

    log_workout_and_meal(page)
    page.locator(".answer a[href='#journal']").click()
    workout = page.locator("#jentries li").filter(has_text="Workout")
    edit = workout.get_by_role("button", name="Edit")
    dialog = page.get_by_role("dialog")
    note = dialog.get_by_label("Note")
    activity = dialog.get_by_label("Activity")
    save = dialog.get_by_role("button", name="Save changes")
    edit.click()
    note.fill("My custom drill 3x8")
    expect(activity).to_have_value("unknown")
    save.click()
    expect(workout).to_contain_text("No muscle match")
    expect(page.locator(".body-stage .logged")).to_have_count(1)
    expect(page.locator('[data-region="digestive"].logged')).to_be_visible()
    edit.click()
    activity.select_option("shoulder_training")
    expect(note).to_have_value("My custom drill 3x8")
    save.click()
    expect(workout.locator("strong")).to_have_text("Workout · Shoulder training")
    expect(page.locator('[data-region="shoulders"].logged')).to_have_count(4)
    page.reload()
    expect(workout).to_contain_text("My custom drill 3x8")
    expect(workout.locator("strong")).to_have_text("Workout · Shoulder training")

    edit.click()
    note.fill("3 sets of squats and pull-ups")
    activity.select_option("plank")
    save.click()
    expect(dialog.get_by_role("alert")).to_contain_text("different workout")
    expect(note).to_have_value("3 sets of squats and pull-ups")
    activity.select_option(label="Detect from note")
    save.click()
    expect(workout.locator("strong")).to_have_text("Workout · Mixed workout")
    expect(page.locator('[data-region="shoulders"].logged')).to_have_count(0)
    for region in ("quads", "glutes", "lats", "biceps"):
        expect(page.locator(f'[data-region="{region}"].logged')).to_have_count(2)
    remove_workout_and_meal(page)


def test_assistant_undo_still_removes_the_whole_submission(page):
    from playwright.sync_api import expect

    log_workout_and_meal(page)
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(page.locator(".answer-text").last).to_have_text("Entry removed: 2")
    page.get_by_role("link", name="Workouts & meals", exact=True).click()
    expect(page.locator("#jstatus")).to_have_text("0 entries")
    expect(page.locator("#jentries li")).to_have_count(0)


@pytest.mark.parametrize(
    "status,body,message",
    [
        (
            200,
            {
                "status": "model_error",
                "answer": "The model service is temporarily unavailable.",
                "explanation_status": "not_applicable",
                "cards": [],
            },
            "The model service is temporarily unavailable.",
        ),
        (
            409,
            {"detail": "stale"},
            "This clarification expired or was already used. Start a new question.",
        ),
        (429, {"detail": "limited"}, "Too many questions. Wait before trying again."),
        (503, {"detail": "unavailable"}, "The service is not ready."),
    ],
)
def test_visible_errors_preserve_the_question_workflow(page, status, body, message):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(status=status, json=body, headers={"Retry-After": "1"}),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer").last).to_contain_text(message)
    expect(page.get_by_role("button", name="Send question", exact=True)).to_be_enabled(timeout=5000)


def test_card_kinds_safe_text_and_unverified_answer(page):
    from playwright.sync_api import expect

    connect(page)
    cards = [
        {
            "kind": "daily_table",
            "title": "Daily values",
            "rows": [{"date": "2026-11-24", "display": "54 bpm"}],
        },
        {
            "kind": "comparison",
            "title": "Two periods",
            "unit": "bpm",
            "baseline": {
                "display": "54 bpm",
                "start_date": "2026-11-11",
                "end_date": "2026-11-17",
                "days_with_data": 4,
                "days_in_window": 7,
            },
            "current": {
                "display": "55 bpm",
                "start_date": "2026-11-18",
                "end_date": "2026-11-24",
                "days_with_data": 6,
                "days_in_window": 7,
            },
            "difference": "1",
        },
        {
            "kind": "availability",
            "title": "Coverage",
            "series": [{"provider": "healthkit", "metric": "steps", "local_days_with_records": 6}],
        },
        {
            "kind": "reference",
            "title": "Reference",
            "text": "General reference text",
            "source_url": "javascript:alert(1)",
        },
        {
            "kind": "reconciliation",
            "title": "Device estimate",
            "text": "An illustrative estimate",
            "warning_text": ["Data may not be sufficient."],
        },
    ]
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(
            json={
                "status": "answered",
                "answer": "<img src=x onerror=alert(1)>",
                "model_text": "DO NOT DISPLAY RAW MODEL TEXT",
                "explanation_status": "unverified",
                "cards": cards,
            }
        ),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_have_text("<img src=x onerror=alert(1)>")
    expect(page.locator(".answer img")).to_have_count(0)
    expect(page.get_by_text("DO NOT DISPLAY RAW MODEL TEXT")).to_have_count(0)
    page.get_by_text("Evidence and sources (5)").click()
    expect(page.locator(".evidence-card")).to_have_count(5)
    expect(page.get_by_role("link", name="Open source")).to_have_count(0)
    expect(page.get_by_text("Data may not be sufficient.", exact=True)).to_be_visible()
    comparison = page.locator('.evidence-card[data-kind="comparison"]')
    expect(comparison).to_contain_text("2026-11-11 to 2026-11-17")
    expect(comparison).to_contain_text("6 / 7 days")
    expect(comparison).to_contain_text("Difference: 1 bpm")


def test_empty_range_and_small_screen(page):
    from playwright.sync_api import expect

    page.set_viewport_size({"width": 390, "height": 844})
    connect(page)
    page.locator("#end-date").fill("2025-01-01")
    page.locator("#end-date").dispatch_event("change")
    expect(page.get_by_text("No records in this date range.", exact=True)).to_have_count(8)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    screenshot(page, "mobile-empty")


def test_expired_token_clears_account_charts_and_history(page):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(status=401, json={"detail": "expired"}),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.get_by_role("heading", name="Ask about your history.")).to_be_visible()
    expect(page.locator("#global-notice")).to_contain_text("The demo session expired")
    expect(page.get_by_role("button", name="Retry demo", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Send question", exact=True)).to_be_disabled()
    expect(page.locator("#turns")).to_be_empty()
    expect(page.locator("#charts")).to_be_empty()


def test_source_change_discards_pending_clarification(page):
    from playwright.sync_api import expect

    connect(page)
    bodies = []

    def respond(route):
        bodies.append(route.request.post_data_json)
        route.fulfill(
            json={
                "status": "needs_clarification",
                "answer": "Choose a metric and dates.",
                "conversation_id": "synthetic-pending-id",
                "conversation_version": 3,
                "clarification": {"version": 1, "fields": []},
            }
        )

    page.route("**/api/v1/assistant/ask", respond)
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("How have I been doing?")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.get_by_role("textbox", name="Your dates, metric, or correction")).to_be_enabled()
    page.get_by_label("Data source", exact=True).select_option("google_health")
    expect(page.get_by_role("textbox", name="Your dates, metric, or correction")).to_have_count(0)
    expect(page.get_by_text("Clarification closed", exact=True)).to_be_visible()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.get_by_role("textbox", name="Your dates, metric, or correction")).to_have_count(1)
    assert len(bodies) == 2
    assert bodies[1]["provider"] == "google_health"
    assert "conversation_id" not in bodies[1]
    assert "conversation_version" not in bodies[1]


@pytest.mark.parametrize(
    "status,label", [("generated", "Answer writer"), ("fallback", "Configured writer")]
)
def test_answer_details_distinguish_writer_from_router(page, status, label):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(
            json={
                "status": "answered",
                "answer": "Synthetic answer for metadata rendering.",
                "explanation_status": "model_generated" if status == "generated" else "verified",
                "narrative_status": status,
                "model": {"name": "qwen3:8b"},
                "narrative_model": {"name": "healthops-writer-focused16-step32:q4_K_M"},
                "cards": [],
            }
        ),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    page.get_by_text("Answer details", exact=True).click()
    expect(page.get_by_text("Routing and tools: qwen3:8b", exact=True)).to_be_visible()
    expect(
        page.get_by_text(f"{label}: healthops-writer-focused16-step32:q4_K_M", exact=True)
    ).to_be_visible()
    expect(page.get_by_text(f"Writer status: {status}", exact=True)).to_be_visible()


def test_verified_comparison_shows_preview_and_keeps_checked_summary(page):
    from playwright.sync_api import expect

    connect(page)
    response = json.loads(Path(__file__).with_name("verified-comparison.json").read_text())
    page.route("**/api/v1/assistant/ask", lambda route: route.fulfill(json=response))
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill(
        "For my step counts yesterday, which device should I trust?"
    )
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_contain_text("Google Health was closer")
    expect(page.locator(".answer-meta")).to_contain_text("checked data summary shown")
    full = page.get_by_text(response["answer"], exact=True)
    expect(full).to_be_hidden()
    page.get_by_text("Answer details", exact=True).click()
    expect(page.get_by_text("The writer was unavailable or ran out of time.")).to_be_visible()
    expect(full).to_be_visible()
    page.get_by_text("Evidence and sources (1)", exact=True).click()
    evidence = page.locator(".evidence-card")
    expect(evidence).to_contain_text(response["cards"][0]["text"])
    for warning in response["cards"][0]["warning_text"]:
        expect(evidence).to_contain_text(warning)


def test_vllm_timings_display_without_ollama_prefill(page):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(
            json={
                "status": "answered",
                "answer": "Synthetic answer",
                "cards": [],
                "explanation_status": "not_applicable",
                "timing": {
                    "request_id": "synthetic-vllm",
                    "total_ms": 150,
                    "spans": [
                        {
                            "stage": "writer",
                            "duration_ms": 140,
                            "outcome": "ok",
                            "model": "synthetic-vllm",
                            "queue_ms": 2,
                            "time_to_first_token_ms": 40,
                            "generation_ms": 90,
                            "mean_itl_ms": 10,
                        }
                    ],
                },
            }
        ),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    page.get_by_text("Request timing", exact=True).last.click()
    timing = page.locator(".request-timing").last
    for label in ["queue:", "time to first token:", "generation:", "mean inter-token latency:"]:
        expect(timing).to_contain_text(label)
    expect(timing).not_to_contain_text("prompt evaluation:")


def test_public_demo_connection_has_no_token_form(page):
    """UI mode contract; gateway identity and origin enforcement have separate HTTP tests."""
    from playwright.sync_api import expect

    credential = json.loads((STATE / "credentials.json").read_text())
    config = json.loads((STATE / "demo.json").read_text())
    page.route(
        "**/demo-config",
        lambda route: route.fulfill(
            json={**config, "local_session": False, "public_session": True}
        ),
    )
    page.route(
        "**/demo-session", lambda route: route.fulfill(json={"token": "public-synthetic-demo"})
    )

    def synthetic_api(route):
        assert route.request.headers["authorization"] == "Bearer public-synthetic-demo"
        route.continue_(
            headers={**route.request.headers, "authorization": f"Bearer {credential['token']}"}
        )

    page.route("**/api/**", synthetic_api)
    page.goto(BASE)
    expect(page.get_by_label("Demo account token")).to_be_hidden()
    expect(page.get_by_role("button", name="Connect account", exact=True)).to_be_hidden()
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(8)
    assert (
        page.evaluate("Object.keys(localStorage).length + Object.keys(sessionStorage).length") == 0
    )


def test_direct_assistant_link_connects_without_redirecting(page):
    from playwright.sync_api import expect

    page.goto(BASE + "/#ask")
    expect(page.get_by_role("heading", name="Ask about your history.")).to_be_visible()
    expect(page.get_by_label("Ask a question or add a detail")).to_be_enabled()
    expect(page.locator("#session-status")).to_be_hidden()
    assert page.url.endswith("#ask")
    page.reload()
    expect(page.get_by_label("Ask a question or add a detail")).to_be_enabled()
    assert page.url.endswith("#ask")


def test_unavailable_demo_retries_once_on_request_without_a_token_prompt(page):
    from playwright.sync_api import expect

    attempts = []

    def session(route):
        attempts.append(route.request.method)
        if len(attempts) == 1:
            route.fulfill(status=503, json={"detail": "synthetic unavailable"})
        else:
            route.continue_()

    page.route("**/demo-session", session)
    page.goto(BASE + "/#ask")
    expect(page.locator("#session-message")).to_contain_text("temporarily unavailable")
    expect(page.get_by_label("Ask a question or add a detail")).to_be_disabled()
    expect(page.locator("input[type=password]")).to_have_count(0)
    assert attempts == ["POST"]
    page.get_by_role("button", name="Retry demo", exact=True).click()
    expect(page.locator("#session-status")).to_be_hidden()
    expect(page.get_by_label("Ask a question or add a detail")).to_be_enabled()
    assert attempts == ["POST", "POST"]
    assert page.url.endswith("#ask")


def test_unconfigured_demo_does_not_offer_manual_credentials(page):
    from playwright.sync_api import expect

    config = json.loads((STATE / "demo.json").read_text())
    page.route(
        "**/demo-config",
        lambda route: route.fulfill(
            json={**config, "local_session": False, "public_session": False}
        ),
    )
    page.goto(BASE)
    expect(page.locator("#session-message")).to_contain_text("not available yet")
    expect(page.get_by_role("button", name="Retry demo", exact=True)).to_be_visible()
    expect(page.locator("input[type=password]")).to_have_count(0)
    expect(page.locator("#refresh")).to_be_disabled()


def test_daily_refresh_updates_visible_dates_and_discards_old_conversation(page):
    """UI clock transition; separate database tests verify actual row replacement."""
    from playwright.sync_api import expect

    config = json.loads((STATE / "demo.json").read_text())
    current = {**config, "local_session": True, "public_session": False, "rolling_dates": True}
    page.route("**/demo-config", lambda route: route.fulfill(json=current))
    connect(page)
    expect(page.get_by_role("button", name="30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.locator("#turns").evaluate("node => { node.textContent = 'Earlier synthetic answer'; }")
    current.update(start_date="2026-10-27", end_date="2026-11-25")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#end-date")).to_have_value("2026-11-25")
    buttons = page.locator("#suggestions button")
    expect(buttons).to_have_count(4)
    for index, question in [
        (1, "How did I sleep after leg day last week? Did I sleep less than usual?"),
        (3, "For my step counts yesterday, which device should I trust?"),
    ]:
        expect(buttons.nth(index)).to_have_text(question)
        buttons.nth(index).click()
        expect(page.locator("#question")).to_have_value(question)
    expect(page.locator("#suggestions")).to_contain_text("past 30 days")
    expect(page.locator("#suggestions")).not_to_contain_text("2026-11-25")
    expect(page.locator("#turns")).to_be_empty()
    expect(page.locator("#ask-notice")).to_contain_text("refreshed for today")
    assert page.url.endswith("#ask")


def test_chart_hover_focus_and_source_highlight(page):
    from playwright.sync_api import expect

    connect(page)
    chart = page.locator(".interactive-chart").first
    google = chart.locator('.chart-channel[data-provider="google_health"]')
    apple = chart.locator('.chart-channel[data-provider="healthkit"]')
    point = google.locator('.point-hit[aria-label*="2026-11-19"]')
    point.hover()
    expect(chart.get_by_role("tooltip")).to_have_text(
        point.get_attribute("aria-label").split(" · ", 1)[1]
    )
    expect(google).to_have_class("chart-channel google_health highlighted")
    expect(apple).to_have_class("chart-channel healthkit dimmed")
    assert google.locator(".series").first.evaluate(
        "el => getComputedStyle(el).stroke"
    ) != apple.locator(".series").first.evaluate("el => getComputedStyle(el).stroke")
    page.get_by_role("heading", name="Your days, at a glance.").hover()
    expect(chart.get_by_role("tooltip")).to_have_count(0)
    point = apple.locator(".point-hit").last
    point.focus()
    expect(chart.get_by_role("tooltip")).to_have_text(
        point.get_attribute("aria-label").split(" · ", 1)[1]
    )
    expect(apple).to_have_class("chart-channel healthkit highlighted")
    expect(google).to_have_class("chart-channel google_health dimmed")
    point.press("Escape")
    expect(chart.get_by_role("tooltip")).to_have_count(0)
    expect(google).to_have_class("chart-channel google_health")
    expect(apple).to_have_class("chart-channel healthkit")


def test_cpu_question_survives_old_browser_timeout(page):
    from playwright.sync_api import expect

    def config_reply(route):
        response = route.fetch()
        route.fulfill(response=response, json={**response.json(), "request_timeout_ms": 1265000})

    page.route("**/demo-config", config_reply)
    connect(page)
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    held = []
    page.route("**/api/v1/assistant/ask", lambda route: held.append(route))
    page.clock.install()
    page.locator("#question").fill("Show my steps from 2026-11-18 to 2026-11-24.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator("[data-waiting]")).to_have_count(1)
    assert len(held) == 1
    page.clock.fast_forward(200000)
    expect(page.locator("[data-waiting]")).to_have_count(1)
    held[0].fulfill(
        json={
            "status": "answered",
            "completion_status": "complete",
            "answer": "The delayed CPU response arrived.",
            "cards": [],
        }
    )
    expect(page.locator("[data-waiting]")).to_have_count(0)
    expect(page.get_by_text("The delayed CPU response arrived.", exact=True)).to_be_visible()
    expect(page.locator(".answer .error")).to_have_count(0)


def test_reference_answer_is_brief_and_sources_start_collapsed(page):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(
            json={
                "status": "answered",
                "completion_status": "complete",
                "explanation_status": "verified",
                "answer": (
                    "Intervals from the same channel overlap; no reliable total exists. [e1.r1]"
                ),
                "cards": [
                    {
                        "kind": "reference",
                        "evidence_id": "e1.r1",
                        "title": "Overlapping intervals",
                        "text": (
                            "Intervals from the same channel overlap; no reliable total exists."
                        ),
                        "source_url": "https://example.test/glossary",
                        "publisher": "HealthOps project",
                    }
                ],
            }
        ),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    page.get_by_label("Ask a question or add a detail").fill(
        "What does overlapping_intervals mean?"
    )
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_contain_text("[e1.r1]")
    expect(page.locator(".answer-sources")).not_to_have_attribute("open", "")
    expect(page.get_by_role("link", name="Open source")).not_to_be_visible()
    page.get_by_text("Sources (1)", exact=True).click()
    expect(page.get_by_role("link", name="Open source")).to_have_attribute(
        "href", "https://example.test/glossary"
    )
    expect(page.get_by_text("[e1.r1] Source excerpt", exact=True)).to_be_visible()
    assert "https://" not in page.locator(".answer-text").inner_text()
    screenshot(page, "focused-reference")


def test_project_source_writer_explanation_and_content_sized_bubbles(page):
    from playwright.sync_api import expect

    connect(page)
    page.route(
        "**/api/v1/assistant/ask",
        lambda route: route.fulfill(
            json={
                "status": "answered",
                "answer": "An estimate is not ground truth. [e1.r1]",
                "narrative_status": "not_eligible",
                "narrative_reason": "reference_extracts",
                "cards": [
                    {
                        "kind": "reference",
                        "evidence_id": "e1.r1",
                        "title": "Model limits",
                        "text": "An estimate is not ground truth.",
                        "source_url": "https://github.com/HuihanCui/ac215_Megatron/blob/milestone4/knowledge/own/reconciliation.md",
                    }
                ],
            }
        ),
    )
    page.route(
        "**/api/v1/knowledge/project-source?*",
        lambda route: route.fulfill(
            json={
                "title": "Model limits",
                "origin": "Project document in this installation's knowledge index",
                "path": "knowledge/own/reconciliation.md",
                "sections": [
                    {"heading": "Limits", "text": "Synthetic models are not ground truth."}
                ],
            }
        ),
    )
    page.get_by_role("link", name="Ask your assistant", exact=True).first.click()
    field = page.get_by_label("Ask a question or add a detail")
    field.fill("Thank you")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".answer-text")).to_contain_text("ground truth")
    short = page.locator(".user-question").first.bounding_box()
    parent = page.locator(".turn").first.bounding_box()
    assert short["width"] < parent["width"] * 0.5
    page.get_by_text("Answer details", exact=True).click()
    expect(
        page.get_by_text("Writer: Not used — this answer quotes source material directly.")
    ).to_be_visible()
    expect(page.get_by_text("not eligible", exact=False)).to_have_count(0)
    page.get_by_text("Sources (1)", exact=True).click()
    expect(page.get_by_role("link", name="Open source")).to_have_count(0)
    page.get_by_role("button", name="View project source").click()
    expect(page.get_by_text("Synthetic models are not ground truth.", exact=True)).to_be_visible()
    field.fill("Long question " * 150)
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.locator(".user-question")).to_have_count(2)
    long = page.locator(".user-question").last.bounding_box()
    assert long["width"] <= parent["width"] * 0.93
    assert long["height"] > short["height"]
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    screenshot(page, "project-source-and-bubbles")
