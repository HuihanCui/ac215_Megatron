"""UI contracts plus a real browser -> gateway -> API -> PostgreSQL journey.

Only the test API replaces the LLM; browser routes are not mocked in the journey test.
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

    credential = json.loads((STATE / "credentials.json").read_text())
    page.goto(BASE)
    page.get_by_label("Demo account token").fill(credential["token"])
    page.get_by_role("button", name="Connect account", exact=True).click()
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(3)


def screenshot(page, name):
    # Only synthetic, connected states; never capture the credential form with a token.
    folder = Path(".local/browser-artifacts")
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}.png"), full_page=True)


def test_local_demo_connects_without_copying_a_token(page):
    from playwright.sync_api import expect

    page.goto(BASE)
    page.get_by_role("button", name="Connect local demo", exact=True).click()
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(3)
    assert page.locator("#token").input_value() == ""
    assert (
        page.evaluate("Object.keys(localStorage).length + Object.keys(sessionStorage).length") == 0
    )


def test_browser_real_api_journey_and_clarification(page):
    from playwright.sync_api import expect

    connect(page)
    screenshot(page, "overview")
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
    page.get_by_label("Additional clarification").fill("steps from 2026-11-18 to 2026-11-24")
    page.get_by_role("button", name="Confirm scope").click()
    expect(page.locator(".answer-meta")).to_have_count(2)
    expect(page.locator(".answer-meta").last).to_have_text(
        "Explanation checked against the evidence cards"
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.get_by_role("button", name="Disconnect and clear history").click()
    expect(page.locator("#turns")).to_be_empty()
    expect(page.locator("#charts")).to_be_empty()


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
    expect(page.get_by_text("No records in this date range.", exact=True)).to_have_count(3)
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
    expect(page.get_by_role("heading", name="Meet your demo account.")).to_be_visible()
    expect(page.locator("#global-notice")).to_contain_text("Your token was rejected")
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
    expect(page.get_by_label("Additional clarification")).to_be_enabled()
    page.get_by_label("Data source", exact=True).select_option("google_health")
    expect(page.get_by_label("Additional clarification")).to_be_disabled()
    page.get_by_label("Ask a question or add a detail").fill("Show my steps yesterday.")
    page.get_by_role("button", name="Send question", exact=True).click()
    expect(page.get_by_label("Additional clarification")).to_have_count(2)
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
    page.get_by_role("button", name="Explore synthetic demo", exact=True).click()
    expect(page.get_by_role("heading", name="Your days, at a glance.")).to_be_visible()
    expect(page.locator(".metric-card")).to_have_count(3)
    assert (
        page.evaluate("Object.keys(localStorage).length + Object.keys(sessionStorage).length") == 0
    )
