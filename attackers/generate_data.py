"""Run many bot variations against the demo form and save them as labeled data (label 0).

Start the server in collect mode, then run this:
  TESSERA_COLLECT=1 .venv/bin/uvicorn api.main:app --port 8000
  .venv/bin/python attackers/generate_data.py [--per-config 8] [--url URL]

Each config name is saved as the session's source, so training can keep every session
from one config on the same side of the train/test split. Runs add to the dataset.
"""

import argparse
import asyncio
import random
from collections import defaultdict
from urllib.parse import urljoin

from bot_simple import DEFAULT_URL, launch, open_form
from bot_smart import SMART, BotConfig, fill_form
from playwright.async_api import async_playwright

FAST, MEDIUM, SLOW = (20, 80), (60, 220), (120, 380)
NOW, SHORT = (0, 150), (50, 300)


def bot(name, **options):
    return BotConfig(name=f"bot_{name}", **options)


CONFIGS = [
    SMART,
    # Instant fill
    bot("simple", method="fill", start_ms=NOW, pause_ms=(0, 0), hide=False),
    bot("fill_hidden", method="fill", start_ms=NOW, pause_ms=(0, 50)),
    bot("fill_patient", method="fill", mouse="jump", start_ms=(2000, 6000), pause_ms=(1500, 5000)),
    bot("fill_curve", method="fill", mouse="curve", pause_ms=(1000, 4000)),
    bot("fill_random_order", method="fill", mouse="line", order="random"),
    # Values set by script
    bot("script_instant", method="script", start_ms=NOW, pause_ms=(0, 0), hide=False),
    bot("script_patient", method="script", mouse="curve", start_ms=(2000, 5000), pause_ms=(1000, 4000)),
    # Pasting, as someone feeding in AI-written answers would
    bot("paste_fast", method="paste", mouse="jump", start_ms=SHORT, pause_ms=SHORT),
    bot("paste_curve", method="paste", mouse="curve", pause_ms=(1500, 5000)),
    bot("paste_reverse", method="paste", mouse="line", order="reverse"),
    # Typing at a constant rate
    bot("constant_fast", delay="constant", delay_ms=(15, 15), start_ms=SHORT, hide=False),
    bot("constant_medium", delay="constant", delay_ms=(90, 90), mouse="line"),
    bot("constant_slow", delay="constant", delay_ms=(180, 180), mouse="curve", backspace_rate=0.05),
    # Typing with uniform random delays
    bot("uniform_fast", delay_ms=FAST, start_ms=SHORT, mouse="jump"),
    bot("uniform_visible", delay_ms=MEDIUM, mouse="line", backspace_rate=0.03, hide=False),
    bot("uniform_keyboard_only", delay_ms=MEDIUM, backspace_rate=0.03),
    bot("uniform_curve", delay_ms=MEDIUM, mouse="curve", backspace_rate=0.06),
    bot("uniform_slow", delay_ms=SLOW, mouse="line", backspace_rate=0.02),
    bot("uniform_random_order", delay_ms=MEDIUM, mouse="curve", order="random"),
    # Typing with human-shaped delays: the hardest to catch
    bot("lognormal_fast", delay="lognormal", delay_ms=FAST, mouse="curve"),
    bot("lognormal_line", delay="lognormal", delay_ms=MEDIUM, mouse="line", backspace_rate=0.05),
    bot("lognormal_curve", delay="lognormal", delay_ms=MEDIUM, mouse="curve", backspace_rate=0.05),
    bot("lognormal_slow", delay="lognormal", delay_ms=SLOW, mouse="curve", backspace_rate=0.10),
    bot("lognormal_visible", delay="lognormal", delay_ms=MEDIUM, mouse="curve",
        backspace_rate=0.05, hide=False),
    # Phones, so that "no mouse" does not simply mean "human"
    bot("phone_fill", method="fill", mouse="tap", phone=True),
    bot("phone_uniform", delay_ms=MEDIUM, mouse="tap", backspace_rate=0.04, phone=True),
    bot("phone_lognormal", delay="lognormal", delay_ms=MEDIUM, mouse="tap", backspace_rate=0.06,
        phone=True),
]


async def run_session(browser, url, cfg, seed):
    page = await open_form(browser, url, hide_headless=cfg.hide, phone=cfg.phone)
    try:
        result = await fill_form(page, cfg, random.Random(seed))
        response = await page.request.post(
            urljoin(url, "/collect"),
            data={"session_id": result["session_id"], "label": 0, "source": cfg.name})
        if not response.ok:
            raise RuntimeError(f"/collect returned HTTP {response.status}: {await response.text()}")
        return result
    finally:
        await page.context.close()


async def main(url, per_config, parallel):
    slots = asyncio.Semaphore(parallel)
    results, failures = defaultdict(list), []

    async with async_playwright() as playwright:
        browsers = {hide: await launch(playwright, hide_webdriver=hide) for hide in (True, False)}

        async def worker(cfg, number):
            async with slots:
                try:
                    result = await run_session(
                        browsers[cfg.hide], url, cfg, f"{cfg.name}-{number}")
                    results[cfg.name].append(result)
                except Exception as error:
                    failures.append(f"{cfg.name}: {error}")

        await asyncio.gather(*(worker(cfg, n) for cfg in CONFIGS for n in range(per_config)))
        for browser in browsers.values():
            await browser.close()

    print(f"{'config':<28}{'saved':>6}{'mean':>7}  ALLOW CHALLENGE BLOCK  (rules)")
    for cfg in CONFIGS:
        rows = results[cfg.name]
        if rows:
            verdicts = [row["verdict"] for row in rows]
            print(f"{cfg.name:<28}{len(rows):>6}{sum(r['score'] for r in rows) / len(rows):>7.2f}"
                  f"  {verdicts.count('ALLOW'):>5}{verdicts.count('CHALLENGE'):>10}"
                  f"{verdicts.count('BLOCK'):>6}")
    print(f"\nSaved {sum(map(len, results.values()))} bot sessions, {len(failures)} failed.")
    for failure in failures:
        print("  FAILED", failure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--per-config", type=int, default=8)
    # More at once is faster, but a busy computer distorts the typing rhythm: at 40, bots
    # with constant delays no longer looked constant.
    parser.add_argument("--parallel", type=int, default=12)
    options = parser.parse_args()
    asyncio.run(main(options.url, options.per_config, options.parallel))
