"""Simple bot: fills every field instantly and submits. Makes no attempt to hide.

Run (with the server running): .venv/bin/python attackers/bot_simple.py
Also holds the browser helpers that the other attackers reuse.
"""

import asyncio
import random
import sys

from playwright.async_api import async_playwright

DEFAULT_URL = "http://localhost:8000/demo/"
TEXT_FIELDS = ["#q1", "#q2", "#q4", "#q5"]

# Made-up answers of varied length. They are typed into the form but never collected.
ANSWERS = {
    "#q1": ["Biology", "Computer science", "Economics and statistics", "Art history",
            "Mechanical engineering", "Nursing"],
    "#q2": ["At home", "The campus library", "A cafe near my apartment",
            "In my dorm room", "Library, third floor"],
    "#q4": ["Quiet music", "Coffee and a clear plan for the day", "Noise cancelling headphones",
            "Studying with a friend who keeps me on track", "Short breaks every half hour"],
    "#q5": ["Start earlier", "I would stop leaving everything to the last night",
            "Use my phone less while reading", "Make a weekly schedule and keep to it",
            "More practice problems, less rereading of notes"],
}


async def launch(playwright, hide_webdriver=False):
    """Start headless Chrome (the installed one) with a fresh temporary profile."""
    args = ["--disable-blink-features=AutomationControlled"] if hide_webdriver else []
    return await playwright.chromium.launch(channel="chrome", headless=True, args=args)


async def open_form(browser, url, hide_headless=False, phone=False):
    options = {"viewport": {"width": 1280, "height": 900}}
    if phone:
        options = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
    if hide_headless:
        # Same browser version, minus the word that gives it away.
        major = browser.version.split(".")[0]
        system = "Linux; Android 10; K" if phone else "Macintosh; Intel Mac OS X 10_15_7"
        options["user_agent"] = (
            f"Mozilla/5.0 ({system}) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{major}.0.0.0 {'Mobile ' if phone else ''}Safari/537.36")
    context = await browser.new_context(**options)
    page = await context.new_page()
    await page.goto(url)
    return page


async def submit(page, action):
    """Run the submitting action and return Tessera's response."""
    async with page.expect_response("**/score") as info:
        await action()
    response = await info.value
    if not response.ok:
        raise RuntimeError(f"/score returned HTTP {response.status}")
    return await response.json()


def pick_answers(rng):
    return {field: rng.choice(options) for field, options in ANSWERS.items()}


def report(name, result):
    # A bot sees only what any browser sees. Scores and reasons are in the database.
    print(f"{name}: {result['verdict']}, {'got a token' if result['token'] else 'no token'}")


async def main(url):
    async with async_playwright() as playwright:
        browser = await launch(playwright)
        page = await open_form(browser, url)
        for field, answer in pick_answers(random.Random()).items():
            await page.fill(field, answer)
        await page.select_option("#q3", index=2)
        report("bot_simple", await submit(page, lambda: page.click("button[type=submit]")))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL))
