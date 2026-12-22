"""Smart bot: hides its automation flags, types with random delays, moves the mouse
between fields, and makes fake corrections.

Run (with the server running): .venv/bin/python attackers/bot_smart.py [url] [runs]
BotConfig and fill_form are parameterized so generate_data.py can vary every behavior.
"""

import asyncio
import math
import random
import sys
from dataclasses import dataclass

from bot_simple import (DEFAULT_URL, TEXT_FIELDS, launch, open_form, pick_answers, report,
                        submit)
from playwright.async_api import async_playwright


@dataclass(frozen=True)
class BotConfig:
    name: str
    method: str = "type"            # type, fill, paste, or script (sets .value directly)
    delay: str = "uniform"          # constant, uniform, or lognormal (closest to people)
    delay_ms: tuple = (50, 200)     # range; for lognormal, the median is its midpoint
    backspace_rate: float = 0.0     # chance per character of a fake typo and correction
    mouse: str = "none"             # none, jump, line, curve, or tap (phones)
    start_ms: tuple = (1000, 3000)  # wait before the first action
    pause_ms: tuple = (300, 1200)   # wait between fields
    order: str = "forward"          # forward, reverse, or random
    hide: bool = True               # hide navigator.webdriver and the headless user agent
    phone: bool = False


# Sessions in one browser share a clipboard, so only one may copy and paste at a time.
CLIPBOARD = asyncio.Lock()

SMART = BotConfig(name="bot_smart", backspace_rate=0.04, mouse="line")


async def wait(rng, limits):
    await asyncio.sleep(rng.uniform(*limits) / 1000)


def key_delay(cfg, rng):
    low, high = cfg.delay_ms
    if cfg.delay == "constant":
        return low
    if cfg.delay == "uniform":
        return rng.uniform(low, high)
    # Lognormal: mostly quick keys with occasional long hesitations, as people type.
    return min(1900, rng.lognormvariate(math.log((low + high) / 2), 0.5))


class Mouse:
    """Moves in small timed steps. page.mouse.move(steps=n) sends them all at once."""

    def __init__(self, page, style, rng):
        self.page, self.style, self.rng = page, style, rng
        self.x, self.y = rng.uniform(100, 900), rng.uniform(100, 700)

    async def click(self, selector):
        if self.style == "none":
            await self.page.focus(selector)
            return
        if self.style == "tap":
            await self.page.tap(selector)
            return
        box = await self.page.locator(selector).bounding_box()
        x = box["x"] + box["width"] * self.rng.uniform(0.2, 0.8)
        y = box["y"] + box["height"] * self.rng.uniform(0.3, 0.7)
        if self.style != "jump":
            await self.travel(x, y)
        await self.page.mouse.click(x, y)
        self.x, self.y = x, y

    async def travel(self, x, y):
        dx, dy = x - self.x, y - self.y
        steps = max(8, int(math.hypot(dx, dy) / self.rng.uniform(8, 16)))
        bend = self.rng.uniform(-0.3, 0.3) if self.style == "curve" else 0
        x0, y0 = self.x, self.y
        for step in range(1, steps + 1):
            t = step / steps
            wobble = 0
            if self.style == "curve":
                t = t * t * (3 - 2 * t)  # speed up, then slow down
                wobble = self.rng.gauss(0, 1.5)
            offset = bend * math.sin(math.pi * t)
            await self.page.mouse.move(x0 + dx * t - dy * offset + wobble,
                                       y0 + dy * t + dx * offset + wobble)
            await asyncio.sleep(0.012)


async def copy(page, text):
    """Put text on headless Chrome's own clipboard, which is separate from the computer's."""
    await page.evaluate("""text => {
        const scratch = document.body.appendChild(document.createElement("textarea"));
        scratch.value = text;
        scratch.select();
        document.execCommand("copy");
        scratch.remove();
    }""", text)


async def enter_text(page, field, text, cfg, rng):
    if cfg.method == "fill":
        await page.fill(field, text)
    elif cfg.method == "script":
        await page.eval_on_selector(field, "(el, text) => { el.value = text; }", text)
    elif cfg.method == "paste":
        await page.keyboard.press("ControlOrMeta+V")
    else:
        for character in text:
            if rng.random() < cfg.backspace_rate:
                await page.keyboard.press(rng.choice("abcdefghijklmnopqrstuvwxyz"))
                await asyncio.sleep(key_delay(cfg, rng) / 1000)
                await page.keyboard.press("Backspace")
                await asyncio.sleep(key_delay(cfg, rng) / 1000)
            await page.keyboard.press("Space" if character == " " else character)
            await asyncio.sleep(key_delay(cfg, rng) / 1000)


async def fill_form(page, cfg, rng):
    """Fill and submit the demo form as the config describes. Returns Tessera's response."""
    answers = pick_answers(rng)
    fields = TEXT_FIELDS[:2] + ["#q3"] + TEXT_FIELDS[2:]
    if cfg.order == "reverse":
        fields.reverse()
    elif cfg.order == "random":
        rng.shuffle(fields)

    mouse = Mouse(page, cfg.mouse, rng)
    await wait(rng, cfg.start_ms)
    for field in fields:
        if field == "#q3":
            await page.select_option(field, index=rng.randint(1, 4))
        else:
            if cfg.method == "paste":
                async with CLIPBOARD:
                    await copy(page, answers[field])
                    await mouse.click(field)
                    await enter_text(page, field, answers[field], cfg, rng)
            else:
                if cfg.method != "script":
                    await mouse.click(field)
                await enter_text(page, field, answers[field], cfg, rng)
        await wait(rng, cfg.pause_ms)

    async def press_submit():
        if cfg.mouse == "none":
            await page.eval_on_selector("form", "form => form.requestSubmit()")
        else:
            await mouse.click("button[type=submit]")

    return await submit(page, press_submit)


async def main(url, runs):
    async with async_playwright() as playwright:
        browser = await launch(playwright, hide_webdriver=True)
        for run in range(runs):
            page = await open_form(browser, url, hide_headless=True)
            report(f"bot_smart run {run + 1}", await fill_form(page, SMART, random.Random()))
            await page.context.close()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL,
                     int(sys.argv[2]) if len(sys.argv) > 2 else 1))
