"""Run against a synthetic public-mode stack using two independent browser cookie jars."""

import os

import pytest

pytestmark = pytest.mark.browser


@pytest.mark.skipif(
    not os.getenv("HEALTHOPS_PUBLIC_BROWSER_TEST_URL"), reason="Public synthetic gateway required"
)
def test_private_journals_across_browser_sessions(browser):
    from playwright.sync_api import expect

    origin = os.getenv("HEALTHOPS_PUBLIC_BROWSER_TEST_URL")
    if not origin:
        pytest.skip("Set HEALTHOPS_PUBLIC_BROWSER_TEST_URL to a synthetic HTTPS gateway.")
    a, b = [browser.new_context(ignore_https_errors=True) for _ in range(2)]
    try:
        pages = [ctx.new_page() for ctx in (a, b)]
        receipts = []
        for page, note in zip(
            pages, ("Yesterday I did seated calf raises", "Yesterday I ate noodles"), strict=True
        ):
            page.goto(origin + "/#ask")
            page.locator("#question").fill(note)
            with page.expect_response(
                lambda r: r.url.endswith("/api/v1/assistant/ask")
            ) as response:
                page.locator("#send").click()
            data = response.value.json()
            assert response.value.ok, (response.value.status, data)
            assert data.get("journal_receipt"), data.get("answer")
            receipts.append(data["journal_receipt"])
            day = data["journal_evidence"][0]["day"]
            page.locator(".answer a[href='#journal']").click()

        for page, expected in zip(pages, ("seated calf raise", "noodles"), strict=True):
            page.reload()
            page.locator("#jday").fill(day)
            page.locator("#jday").dispatch_event("change")
            expect(page.locator("#jentries li")).to_have_count(1)
            expect(page.locator("#jentries li")).to_contain_text(expected)
            expect(page.locator("#jweek .has-entry")).to_have_count(1)

        for region in ("soleus", "gastrocnemius"):
            paths = pages[0].locator(f'#jback [data-region="{region}"].logged')
            expect(paths).to_have_count(2)
            paths.first.click()
            expect(pages[0].locator("#jstatus")).to_contain_text(region)
            expect(pages[0].locator("#jentries li")).to_contain_text("seated calf raise")
            expect(pages[1].locator(f'#jback [data-region="{region}"].logged')).to_have_count(0)

        def ask(page, question, **extra):
            return page.evaluate(
                """async body => {
              const response = await fetch('/api/v1/assistant/ask', {
                method:'POST', headers:{Authorization:'Bearer public-synthetic-demo',
                'Content-Type':'application/json'}, body:JSON.stringify(body)});
              if (!response.ok) throw Error('Unexpected response '+response.status);
              return (await response.json()).answer;
            }""",
                {"question": question, "timezone": "America/New_York", **extra},
            )

        for page, foreign in zip(pages, reversed(receipts), strict=True):
            assert ask(page, "Undo my last entry", journal_receipt=foreign).endswith("0")
        for page, own, note, other in zip(
            pages,
            receipts,
            ("seated calf raise", "noodles"),
            ("noodles", "seated calf raise"),
            strict=True,
        ):
            answer = ask(page, "Show my journal for " + day)
            assert note in answer and other not in answer
            assert ask(page, "Undo my last entry", journal_receipt=own).endswith("1")
    finally:
        a.close()
        b.close()
