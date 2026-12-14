"""Competitor-sentiment prompts: how ChatGPT talks about each main competitor when asked about it directly.

The same six questions are asked about every competitor, so they compare like for like, and five of them match
your own brand-sentiment prompts word for word (config/prompts.csv), so you can line up against them:

    Is {X} accurate?                            What are the downsides of {X}?
    How much does {X} cost?                     What do marketers say about {X}?
    When should you not use {X}?                Is {X} a good choice for agencies?

Each prompt's topic is "<brand> sentiment" (brand = its brands.yaml name) in the "Competitor sentiment" category.
They're kept out of visibility (the answers are about the competitor, not a buying question) and the judge grades
the competitor named in the prompt, whether or not the answer names you. See the 🧪 Competitor sentiment tab.

Added INACTIVE (active=false): nothing runs or costs anything until you switch them on.
Run:            uv run python scripts/add_competitor_sentiment_prompts.py
Switch on:      uv run python scripts/add_competitor_sentiment_prompts.py --activate     (US, daily)
Switch off:     uv run python scripts/add_competitor_sentiment_prompts.py --deactivate
Safe to re-run: prompts already in the file (same id) are skipped.
"""
import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from trydecoding import extract, metrics  # noqa: E402

CATEGORY = "Competitor sentiment"
TAGS = "Competitor sentiment"
QUESTIONS = metrics.COMP_QUESTIONS
# brands.yaml name -> how the prompt writes it. EXAMPLE: list your own main competitors here.
COMPETITORS = {
    "Profound": "Profound",
    "Peec AI": "Peec AI",
    "Otterly.AI": "Otterly.AI",
}


def pid(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def main(argv: list[str]):
    pf, tf = ROOT / "config" / "prompts.csv", ROOT / "config" / "topics.csv"
    prompts = list(csv.DictReader(open(pf, newline="", encoding="utf-8")))
    topics = list(csv.DictReader(open(tf, newline="", encoding="utf-8")))
    if argv and argv[0] in ("--activate", "--deactivate"):
        on = argv[0] == "--activate"
        n = 0
        for p in prompts:
            if p["tags"] == TAGS:
                p["active"] = "true" if on else "false"
                n += 1
        _write(pf, prompts)
        print(f"{n} competitor-sentiment prompts {'switched on (daily, US)' if on else 'switched off'}")
        return
    have = {p["prompt_id"] for p in prompts}
    added = 0
    for brand, written in COMPETITORS.items():
        topic = f"{brand} sentiment"
        for q in QUESTIONS:
            text = q.format(x=written)
            assert not extract.own_names(text), text
            assert brand in extract.find_mentions(text), f"{brand} not detected in: {text}"
            i = pid(text)
            if i in have:
                continue
            prompts.append(dict(prompt_id=i, topic=topic, tags=TAGS, en_regions="United States", active="false",
                                text_en=text))
            topics.append(dict(prompt_id=i, category=CATEGORY, topic=topic, branded="false", original_topic=topic,
                               prompt=text))
            added += 1
    _write(pf, prompts)
    _write(tf, topics)
    print(f"{added} competitor-sentiment prompts added ({len(COMPETITORS)} competitors x {len(QUESTIONS)} questions), "
          "inactive. Switch on with --activate.")


def _write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main(sys.argv[1:])
