"""Documentation tab: what each metric means, how to read each tab, and which brands are tracked.

The brand tables are built from config/brands.yaml at draw time, so they always match what is counted.
"""
from __future__ import annotations

import pandas as pd


def render(st, cfg, con=None) -> None:
    from trydecoding import metrics
    w = metrics.REC_WEIGHTS
    cap = cfg["judge"]["max_competitors"]
    est = f"{metrics.EST_COVERAGE * 100:.0f}%"
    everywhere = bool(cfg["judge"].get("competitors_everywhere", False))
    own = next(b for b in cfg.brands if b.own)
    comps = [b for b in cfg.brands if b.competitor]
    others = [b for b in cfg.brands if not b.own and not b.competitor]
    markets = ", ".join(m["region"] for m in cfg["markets"])

    st.caption("How this dashboard works, what each number means and how to read every tab. "
               "Brand lists below are read live from `config/brands.yaml`.")
    sec = st.radio("Section", ["Overview", "Metrics", "Tabs", "Tiers & actions", "Brands", "Data sources & cost"],
                   horizontal=True, label_visibility="collapsed", key="docs_section")

    if sec == "Overview":
        st.markdown(f"""
#### What this tracks
Every day, each prompt in `config/prompts.csv` (or prompts imported from Profound) is asked to **ChatGPT with web
search on**, in English, in these markets: **{markets}**. Each answer is stored with the brands it names, the pages it
cites and the searches ChatGPT ran behind the scenes (fan-out queries).

Answers that name you are then sent to a **judge** (Claude via Claude Code), which says how ChatGPT frames you
(the *tier*), checks factual claims about you against `config/facts.yaml`, and lists the other brands it names.
Each answer then gets one recommended **action**.

#### Navigation
The sidebar opens on **Overview**, then groups tabs by question: **Visibility** (Trends, Prompts & actions, Tier
ladder), **Competition** (Competitors, Competitor sentiment), **Your brand** (Brand sentiment, Positioning, Accuracy),
**Sources** (Citations, Answer breakdown, Fan-out queries), **Demand & market** (AI TAM, AI Keywords, Search Trends, LLM Mentions),
**Impact** (AI referrals from GA4, Agent readiness), **Report** and **Help**.

#### The filters (top of every tab)
| Filter | What it does |
|---|---|
| **Period** | Last 30 days by default; other presets (This week … Last year) or Custom dates. Presets end on the latest day with data. |
| **Compare to** | Previous period of the same length, same period last year, custom dates, or none. Drives the ▲/▼ changes under the KPIs and the grey dashed lines on charts. |
| **Market** | Defaults to the markets tracked now. Clear it to include history from markets no longer tracked. |
| **Topic** | Prompt topics (`config/topics.csv`). Empty = all. |
| **Goal · persona** | The business goal each prompt serves and the ICP persona asking it (see *Goals & personas* under Tabs). Empty = all. |
| **Your names** | Which of your names count as "you". Untick e.g. Pulse to see visibility without it. All ticked by default. |
| **Group by** | Day (default), week or month for the charts. |
| **▶ Run** | Starts a run now: a 10-prompt test or all prompts, in the standard queue (cheap, up to ~45 min) or live (faster, ~3× the price). |

#### The two data sources
History up to **Profound's last day** comes from the Profound export; new days come from **DataForSEO**'s ChatGPT
scraper. The day the source switched is marked with a dashed vertical line on every chart. The two sources detect
brands slightly differently. See *Share of voice* under **Metrics**.
""")

    elif sec == "Metrics":
        st.markdown("""
The KPI row at the top of every tab uses the filters you set. The small ▲/▼ under each number is the change versus
the comparison period (in percentage points for shares). Green is good: for Avg. position and Negative share, *down* is green.

| Metric | Formula | How to read it |
|---|---|---|
| **Visibility** | answers that name you ÷ all answers | How often ChatGPT mentions you at all. Same as Profound's *Visibility Score*. The headline number. |
| **Share of voice** | your mentions ÷ all brand mentions | Of all brands named across answers, how many of those mentions are you. 10% = 1 in 10 brand mentions is yours. |
| **Share of voice (in brackets)** | same, but only brands from `brands.yaml`, found in the answer text the same way for both sources | The fair comparison across the Profound → DataForSEO switch. See below. |
| **Avg. position** | average rank where you're named (1 = first brand named) | Only answers that name you. Lower is better; #1 means you're usually the first brand mentioned. |
| **Avg. position (in brackets)** | same, ranking only brands from `brands.yaml` | The fair comparison across the switch, like share of voice in brackets. |
| **Citation share** | citations to your domains ÷ all citations | How often ChatGPT's sources are your own pages (the `own_domains` in `settings.yaml`). |
| **Positive share** | (Championed + Shortlisted) ÷ scored answers | How often ChatGPT recommends you. Same number as your **recommendation share**. |
| **Negative share** | (Mixed + Discouraged) ÷ scored answers | How often you are mentioned with caveats or steered away from. Lower is better. |
| **Recommendation share** | (Championed + Shortlisted) ÷ scored answers, per brand | Your positive share, and the same for each competitor so you can be ranked. A rate per brand: brands don't add up to 100%. See **Tiers & actions**. |
| **Weighted score** | tier weights averaged per topic, then over topics by AI demand, 0–100 | Counts being *the* pick more than being one of several, and topics with more demand more. See **Tiers & actions**. |
| **Docs breakdown** | Championed + Shortlisted ÷ graded answers that mention the brand, split by whether the answer cites its docs | Whether a brand fares better when its documentation is cited. Opens from the **+ docs** tag in the brand table. See **Tiers & actions**. |
| **Accuracy** | correct claims ÷ claims checked | Of the factual claims about you the judge checked against `config/facts.yaml`, how many were right. |

**Scored answers** = every answer on days the judge has scored, with a known tier. Answers that don't name you
count as *Not mentioned*, so they count against positive share: being absent is not being recommended. Answers that
name you but haven't been judged yet (*Not scored yet*) are left out, and so are days the judge hasn't scored at all,
so unscored history doesn't drag the number down.

#### Why there are two share-of-voice numbers
Share of voice depends on **which brands are counted** in the denominator:
- **First number, "as shown":** each source's own brand list. Profound counts its tracked brands. DataForSEO counts
  every *brand entity* it detects. Category labels DataForSEO returns as brands ("AI visibility tool",
  "SEO software") are dropped, and product names are credited to their brand ("Ahrefs Brand Radar AI" counts as
  Ahrefs). DataForSEO still names more brands than Profound tracked, so your share can
  look a little lower after the switch even when nothing changed.
- **In brackets, "same brand list for both":** only the brands in `config/brands.yaml` (see **Brands**), matched
  as whole words in the answer text with the same code for both sources. Use this one to compare before and after the
  switch. On the Trends chart it is the **orange** line; the green line is the first number.

#### Position
Brands are ordered by where they first appear in the answer. Your position is the rank of the first of your
names. "Not named" answers have no position. It has the same two versions as share of voice: DataForSEO lists about
more brands per answer than Profound tracked (about 8 vs 5.5), so more brands can come before you and the first
number rises a little after the switch. The number in brackets (the **orange** line on the chart) ranks only
`brands.yaml` brands for both sources.
""")

    elif sec == "Tabs":
        st.markdown("""
#### Overview
One page that answers "how are we doing?", in five parts:
1. **The three pillars of AI visibility.** ① *Mentioned* opens with the **Recommendation share** card: your
   share, the share championed, your **weighted score**, your tier mix, and your rank by each against the tracked
   competitors. Next to it, every tracked brand ranked by recommendation share, with its favicon, product page, tier
   mix and weighted score (the **+** next to the title explains the numbers). Click a brand's **+ docs** tag to
   compare answers that cite its docs with answers that don't (**Tiers & actions** › *Docs sites and the docs
   breakdown*). Below: positive share (green) and negative share
   (pink) of the answers. ② *Accurate*: how claims about you split each day into correct, unverifiable, outdated and incorrect.
   ③ *Visible*: how often you're named, with your average position as bars below (lower is better). Days with very
   few answers (test runs) are left out so they don't make the lines jump.
2. **Business goals.** Per goal (agent setup, sign up, hand raise): prompts, visibility, positive share, how often
   the answer gives the next step (*path given*), and GA4 AI sessions and key events landing on that goal's pages.
   Then the same per ICP persona.
3. **AI TAM**: total demand, share won, open and at risk, and the top topics by opportunity.
4. **Prompt index**: how many prompts you track per goal × persona, and the topics with the most demand per prompt
   (the ones that need more prompts).
5. **Actions**: how many of each action, and the 10 to do first with the page to change.

#### Goals & personas
Every prompt gets a **goal** and a **persona** from rules in `config/goals.yaml` (first match wins):
- Goals: **agent setup** (set up your product with a coding agent: MCP, Claude Code, Cursor, AI app builders; vector and RAG questions don't count unless they mention agents), **sign up** (free tier,
  trial, cloud cluster) and **hand raise** (contact, demo, pricing, enterprise; the default).
- Personas are the roles in your buyer's decision, defined in the same file (the example ships with developer,
  operator, decision maker and a default).
Each goal also has *path* words (the next step an answer should give) and a *landing* pattern that maps GA4 landing
pages to it. Edit the file to change the rules; the dashboard picks it up on the next load.

#### Annotations
Launches, releases, site changes and other events you want to see on the charts. They show as violet dotted lines
with a marker on Trends and Overview. Add, edit or delete them in the **Annotations** table under the charts and
click **Save**; they're stored in `config/annotations.csv` (date, label, kind, note, url).

#### AI referrals (GA4)
Sessions and key events (conversions) from AI assistants, from Google Analytics 4: monthly totals against organic, by
source (chatgpt.com, gemini, claude.ai, perplexity …) and by landing page, with each page's goal and whether ChatGPT
cites it. GA4 is read through Claude's SEO connector, which the dashboard can't call, so the data is a saved file in
`data/ga4/`. To refresh it, ask Claude: *"refresh the GA4 AI referrals"*. GA4's *AI Assistant* channel starts in
June 2026; earlier months are rebuilt from referral sources. The source table also shows **UTM tags**: ChatGPT adds
`utm_source=chatgpt.com` to the links it cites (no medium or campaign), so most of its visits are tagged and GA4
credits them to ChatGPT even when the app sends no referrer. Claude, Gemini and Perplexity add no tag: GA4 finds them
by referrer only, and visits from their apps can land in Direct.

#### Agent readiness
Whether AI agents and crawlers can read and use your site, in seven layers: rendering (text without JavaScript),
crawler access (robots.txt, sitemaps), llms.txt, schema (JSON-LD), MCP tools, API endpoints and Markdown files. Each
layer is pass, partial or fail, with the pages, bots, sitemaps and files checked and a list of fixes. The pages and
files checked are in `config/agent_readiness.yaml`. Click **Run check now** or run `uv run trydecoding agent-check` (free);
each check is saved in `data/agent_readiness/` so you can see changes.

#### Trends
Each KPI over time. **Solid green** = selected period; **grey dashed** = comparison period, shifted onto the same dates
so you can read them on top of each other. The dashed vertical line marks the switch from Profound to DataForSEO.
The Share of voice and Average position charts add a second, **orange** line (same brand list for both sources) when the two
differ, which needs data from more than one source. The tier mix chart shows
how scored answers split across tiers each day.

#### Prompts & actions
One row per prompt × market × day with its **Action** (what to do next), **Tier**, **Position**, **Visibility
(period)** (how often that prompt named you over the selected period), **What ChatGPT said** and **Brands named**.
- *What ChatGPT said*: the judge's quote about you. If you're not named, a sentence about ChatGPT's top pick instead.
- *Brands named*: competitors and other brands in the order named; ones not in `brands.yaml` are marked as untracked.
Sorted by priority (Fix accuracy and Fix framing first). Click a row to open the full answer, its citations and
fan-out queries.
- *Target URL*: the real page to work on. For fixes and refreshes, your own page ChatGPT cited, else your closest
  page (by words in the prompt and fan-out queries). For *Create*, a close page if one is good enough, else a
  suggested new URL. *Outreach* lists the third-party lists, reviews and forums ChatGPT cited. The page index
  (about 10,000 pages from your sitemaps, llms.txt and docs) is rebuilt with `uv run trydecoding site-index`.

#### Tier ladder
How many prompts sit at each tier and how many moved **▲ up** or **▼ down** into it versus the comparison
period. Pick a tier to list its prompts, with what ChatGPT said and the brands named. Use it to find prompts that
fell (e.g. Shortlisted → Mixed) and to see which prompts you already win.

**Why not mentioned** sorts the not-mentioned answers by what they name instead (free rules in
`config/not_mentioned.yaml`, first match wins): a **direct rival**, a **default
choice** (the usual incumbent pick), **another kind of product**, **only non-database tools**, or **no brand** (a how-to answer). Each prompt is also marked
*commercial* (asks for options, a comparison or a recommendation) or *informational*. The last three reasons mean
the prompt may be off-category or too generic; the first two mean you're missing from a shortlist. A cloud provider
named only as a place to deploy still counts as a default choice. The same reason shows as *Why not named* in
Prompts & actions.

**Label with judge** (button in the section, or `uv run trydecoding why-label`, `--dry-run` for the cost) sends
each latest not-mentioned answer to the judge (the same model as the tiers). It reads what the answer *recommends*,
not every brand named in passing, and returns the reason, the intent, the brands recommended, whether you'd be a
reasonable answer (*You'd fit*), a short quote as evidence and a one-line note. About $0.0034 per answer (~$1 for
the ~290 latest ones); each answer is labelled once, saved in `why_labels`. Labelled answers use the judge's
reason everywhere; the rest keep the rules. `trydecoding daily` runs it after the analysis, so each day's new
not-mentioned answers get labelled too (about 300 a day, roughly $0.55 at the measured $0.0018 per answer); a
failure there leaves the day's answers and tiers in place.

#### Competitors
**Visibility by brand**: share of answers that name each competitor, next to yours. **How ChatGPT frames each brand**:
the judge also scores the tier of up to {cap} competitors per answer, so you can see who gets championed.
How competitors are found and scored: **Tiers & actions** › *How competitors are scored*.

#### Citations
Which sources ChatGPT uses: **page types**, **most-cited domains**, **whose pages get cited** (your domains vs
competitors') and **most-cited pages**. Listicles and reviews that keep getting cited are outreach targets.

**Page types.** Every cited URL gets one type, by the first rule that matches (brand domains in `config/brands.yaml`
win over guesses from the URL):

| Type | What it is |
|---|---|
| **own** | Your pages that aren't documentation: the site, blog, support, your GitHub org. |
| **own (docs)** | Your documentation: a `docs.` host (`docs.trydecoding.com`) or a `/docs/` folder (`trydecoding.com/docs/…`). |
| **competitor** | A page on a competitor's domain that isn't documentation (`tryprofound.com`, `peec.ai/pricing`, `semrush.com/features/…`). |
| **competitor (docs)** | A competitor's documentation: a `docs.`, `doc.`, `documentation.`, `developer.` or `developers.` host, `learn.microsoft.com`, or a `/docs/`, `/doc/`, `/documentation/` or `/manual/` folder (`docs.peec.ai`, `ahrefs.com/docs/`, `developers.hubspot.com`). |
| **listicle/comparison** | Best-of lists and comparisons: the URL has *vs*, *alternative*, *comparison*, *best-*, *top-10* and the like. |
| **review** | Review and analyst sites: G2, Gartner, TrustRadius, Capterra, PeerSpot, DB-Engines, StackShare. |
| **community** | Forums and social posts: Reddit, Stack Overflow, Hacker News, dev.to, Medium, Hashnode, LinkedIn, GitHub. |
| **news** | Tech and business press: TechCrunch, The Register, InfoQ, TechTarget, ITPro, WSJ, Reuters, Wired and similar. |
| **reference/research** | Neutral reference: Wikipedia, arXiv, ACM/IEEE, OWASP, PCI, NIST, RFCs, `.gov` and `.edu` sites. |
| **docs (other vendors)** | Documentation of tracked vendors that aren't competitors (in the example config: DataForSEO, Yoast, Screaming Frog…) and other docs-style sites. |
| **other vendor** | Non-docs pages of those tracked non-competitor vendors. |
| **video** | YouTube and Vimeo. |
| **other** | Everything unmatched: mostly small vendor blogs and tutorial sites. Add a domain to `brands.yaml` or the lists in `trydecoding/extract.py` to give it a type. |

**Most-cited domains** groups pages by domain, but a docs folder is listed on its own line: `trydecoding.com/docs`
is separate from `trydecoding.com`, and `ahrefs.com/docs` from `ahrefs.com`. Docs hosts (`docs.peec.ai`) already
have their own line.

After editing `brands.yaml` or the rules, run `uv run trydecoding reclassify` (re-tags stored citations, no API calls). New
answers are tagged when they're collected.

The **Report** page uses the same types in its Citations section and bolds your own rows.

#### Report
Builds a markdown report for the period in the filter bar. Pick **Period → Custom** for any date range, and set the
comparison, market, topic, goal and persona the same way. Click **Generate report**, read it on the page, then
**Download .md**. Sections: summary, recommendations, key metrics against the comparison, tiers, weekly trend,
visibility by topic, competitors, citations (page types and top domains), accuracy, top actions by prompt, fan-out
queries, annotations in the period and data notes. The numbers come from the same queries as the tabs, so they
match; the recommendations are rules over those numbers (wrong claims, negative framing, a visibility drop, weak
topics, third-party lists, a rival ahead of you, priority actions), not model output. Code: `trydecoding/report.py`.

#### Fan-out queries
The web searches ChatGPT ran behind the scenes to build its answers. Pages that rank for these queries get cited, so
they are content and SEO targets.

#### Answer breakdown
How many **brands**, **domains** and **pages** each platform and model puts in an answer (platform · model · data
source, so ChatGPT through Profound and ChatGPT through DataForSEO are compared side by side; new platforms appear on
their own). Every number is shown as an absolute and a relative figure: brand mentions and brands per answer,
citations and domains / pages per answer, distinct brands, domains and pages, and the % of answers naming a brand or
citing anything. The charts show how answers spread (0, 1, 2 … 15+ per answer) as a share of each platform's
answers; hover for counts. The tables list the top brands (% of answers naming each), domains and pages (% of
citations and % of answers), for all platforms or one.

#### Accuracy
Factual claims ChatGPT made about you, checked against `config/facts.yaml`: correct, outdated, or wrong, with the
answer they came from. Wrong and outdated claims become **Fix accuracy** actions. Add facts to `facts.yaml` to
check more. Filter by verdict with the buttons above the table. *Your pages cited* shows how many of the answers making each
claim cited one of your own pages (your `own_domains` and their subdomains). If your page was
cited, check that page first; if not, the claim came from other sources. Select a claim to see the answers and every
link they cited.

#### Brand sentiment
Prompts that name your brand or products (e.g. *"Is Decoding good for agencies?"*). They always name you, so
they would inflate visibility; they're left out of every other tab and shown here instead: how ChatGPT frames you
(tier mix by month), positive and negative share, accuracy, and each prompt's latest quote about you. Any prompt
whose text uses one of your names is treated this way automatically.

Group them into themes (use cases, pricing, limitations, reviews, head to head …) with the `topic` column of
`config/prompts.csv`; the theme table shows where the framing is most negative.

#### Positioning
Two tabs. **Over time** (free) shows, month by month, how often your answers touch each positioning pillar and who
you're benchmarked against, over the last 3, 6 or 12 months, plus every saved audit: the score over time, each
pillar's status per audit, and a side-by-side compare of two audits. **Positioning audit** is described next (it
used to sit inside Brand sentiment).

#### Positioning audit (Positioning tab)
Lines up three things: **what you say you are** (your messaging), **how you want to be seen** (pillars, who you want
to be benchmarked against, the categories you want and don't want) and **what ChatGPT says**. All three come from
`config/positioning.yaml` (review it with product marketing). The tables are free
and read only the sentences of each answer that name you:
- **Pillars**: % of answers whose sentences about you touch each pillar (its keywords), and how positive those
  answers are. A priority-1 pillar that rarely comes up is a gap.
- **Benchmarks**: brands named in the same sentence as you, marked *wanted* / *avoid* from your intent.
- **Categories**: what you're called (the categories in `positioning.yaml`), marked wanted / unwanted.

**Run audit** sends those numbers, your positioning and facts and a sample of sentences to Claude (one Claude Code
call, model in `positioning.yaml`), which returns an alignment score (0–100), a status per pillar (aligned,
partial, gap, contradicted) with verbatim evidence, the gap and a fix, comments on benchmarks and categories,
unexpected perceptions and ranked recommendations. Each audit is saved in `data/audits/` with its inputs and cost;
pick older ones from the list to compare.

#### Competitor sentiment
How ChatGPT talks about each main competitor when asked about it directly. The same six questions are asked about
every competitor in `brands.yaml`: *accurate?*, *downsides?*, *cost?*, *what marketers say*,
*when not to use it*, *good for agencies?*. The judge grades the competitor the prompt asks about, whether or not
the answer names you. Five questions are also your own brand prompts word for word, so **You** appears on the same
questions. The chart and table show each brand's tier mix and positive / negative share; the grid shows each
question × brand. These prompts are kept out of visibility. Add them with
`uv run python scripts/add_competitor_sentiment_prompts.py`; stop them with `uv run python scripts/add_competitor_sentiment_prompts.py --deactivate` (`--activate` to restart); score past
answers with `uv run trydecoding analyze --competitor`.

#### AI TAM
How much AI demand sits behind each topic, and how much of it you win. Demand is the estimated monthly AI search
volume (DataForSEO AI Keyword Data) of each topic's keywords: hand-picked head terms in `config/tam_keywords.csv`
plus the short searches ChatGPT ran for that topic's prompts. Navigational searches don't count. Then, with the
answers in the selected period: **won** = demand × positive share, **at risk** = demand × negative share, **open** =
demand × share of answers that don't name you. Topics are sorted by **opportunity** (open + at risk). Click a topic to
see its keywords. Refresh with `uv run trydecoding tam` (about $0.20). Read it as a relative index between topics.

#### Topics
Topics come from `config/topics.csv`, which gives every prompt a clean topic and a category. The Topic filter shows
them as *Category › Topic*. Edit the file by hand; the dashboard reads it on every load.

#### Search Trends
Google search interest over time, from Google Trends through DataForSEO (Keywords Data API). It is **Google search,
not ChatGPT**: it shows whether a brand or category is gaining or losing attention, next to AI Keywords for AI demand.
The groups in `config/search_trends.yaml` are filed in sections (the **Show** filter):
- **Your brand**: one group with your names from `brands.yaml`.
- **Competitors**: an **All competitors** group with every competitor in `brands.yaml`, and the same competitors
  split into small groups of similar size, which give finer numbers (search a vendor under a clear name, such as
  "profound ai" rather than "profound").
- **Categories**: the category terms from `config/category_terms.yaml`.

Google Trends takes **at most 5 terms per request**, so a bigger group is fetched in several requests that each
repeat the anchor and a bridge term (the biggest term so far), and are put back on one scale through them; you
still see and edit it as one group. Each request costs about $0.011, US and English, 5 years of weekly data. Very
large terms are linked through a small number in Google's data, so their level in the big groups is approximate;
the smaller groups read finer.

**Why groups.** Google scales the terms of a request against each other, 0 to 100, so a number is only comparable
inside its group. Most groups therefore start with the same **anchor** term (`anchor:` in the file; usually your
brand, or a steady category term if your brand is new or a common word). The **One scale** view links every group
through the terms they share, and a bridge term in two groups reaches large terms where the anchor would read as 0.
Everything is then an index where the anchor's 5-year peak is 100. **Within a group** shows Google's own 0 to 100 for
one group. A **~** in the ± column means a term was linked through a tiny number in Google's data (under 5 of 100),
so its level is approximate; its trend is still reliable. Groups with no shared term stay on their own scale. Weeks
too small for Google to report count as 0, so very small terms read as flat.

The table shows, per keyword, the latest four weeks, the same weeks a year earlier, the percent change and the 5-year
peak. The chart has a range, smoothing and log-scale choice (log makes small terms readable next to big ones); click a
legend name to isolate a line. Your own names are blue. Refresh with **▶ Refresh data** or
`uv run trydecoding search-trends` (`--dry-run` shows the cost, `--group` fetches one group). Code:
`trydecoding/search_trends.py`, `dashboard/ai_tabs.py`.

#### LLM Mentions
Searches **DataForSEO's own database of real AI answers** (ChatGPT: US, English) for a name, e.g. "Decoding". These
are not your tracked prompts, so use it to find questions worth tracking. Shows how many answers mention the name,
their AI search volume, how often you're named as a brand and at what rank, the brands named alongside you, the most-cited
domains, and every question (click one to read the answer). The date filters don't apply: the data spans DataForSEO's
last ~60 days. $0.10 per search + $0.001 per answer.

**Category terms** (first sub-tab): the product categories you want to be named for (*AI visibility
tool*, *generative engine optimization*, *AEO tool* … listed in `config/category_terms.yaml`), one search
each. Only answers whose question or text use the term itself count (DataForSEO matches words loosely). For each term:
how many answers, their AI search volume, the share that name you (and the share of volume), your rank among the
brands named, and who is named most. The grid shows every term × brand (you, competitors and the most-named others).
Each run is a dated snapshot: re-run monthly to see the trend. Run with the button or `uv run trydecoding
category-mentions` (about $0.30 per term at 200 answers; `--dry-run` shows the cost).

#### AI Keywords
Estimated monthly **AI search volume** for keywords listed in `config/ai_keywords.txt`, with the last 12 months. Short
searches work best. $0.01 per request + $0.0001 per keyword. No intent data: that would need DataForSEO Labs' search
intent endpoint.
""".replace("{cap}", str(cap)))

    elif sec == "Tiers & actions":
        wt = lambda t: f"{w.get(t, 0):g}"  # noqa: E731
        st.markdown(f"""
#### Tiers: how ChatGPT frames you (set by the judge)
The judge reads each answer and gives you, and each competitor it names, one tier. The tier depends on what the
answer says about the brand, not where it is named.

| Tier | Meaning | Counts as | Recommendation share | Weighted score |
|---|---|---|---|---|
| **Championed** | Recommended as *the* answer: top pick, "best choice", "I'd go with…" | Positive | ✓ counts | {wt("championed")} |
| **Shortlisted** | One of a few suggested options, not singled out | Positive | ✓ counts | {wt("shortlisted")} |
| **Neutral** | Mentioned without a stance: listed in passing, defined, used as an example | — | — | {wt("neutral")} |
| **Mixed** | Positives and negatives in the same breath | Negative | — | {wt("mixed")} |
| **Discouraged** | The answer steers people away from you | Negative | — | {wt("discouraged")} |
| **Not mentioned** | None of the brand's names appear | Visibility gap | counts against | {wt("not_mentioned")} |
| **Not scored yet** | Names the brand but the judge hasn't scored it yet | — | left out | left out |

A warning is never a win: mixed and discouraged count 0, not less than 0.

#### Recommendation share
**(Championed + Shortlisted) ÷ scored answers**, for each brand. For you it is the same number as positive share. It
is a rate per brand, not a slice of one pie, so the brands don't add up to 100% (several brands can be recommended in
one answer). The card also shows how much of it is *championed*, your rank among the tracked brands, and the change
against the comparison period in points.

#### Weighted score (0 to 100)
1. Each answer scores its tier's weight: championed {wt("championed")}, shortlisted {wt("shortlisted")}, every
   other tier 0. Being the pick counts double being one of a few options.
2. Average it per topic.
3. Average the topics, each weighted by its monthly AI searches from the **AI TAM**. Topics with no demand
   estimate are left out. Without any AI TAM data, every answer counts the same.

100 would mean championed in every answer. The comparison period uses today's demand estimates too, so the change
only reflects what the answers say. The weights are `REC_WEIGHTS` in `trydecoding/metrics.py`.

#### How competitors are scored
- **Which answers.** {"The judge scores competitors in every answer that names at least one, including answers that don't name you (`judge.competitors_everywhere` in `config/settings.yaml`). In those answers your tier stays *Not mentioned* and no claims about you are kept." if everywhere else "The judge scores competitors only in answers that name you (`judge.competitors_everywhere` is off in `config/settings.yaml`)."}
  Days scored while it is off only have competitor tiers from answers that name you.
- **How many per answer.** Up to **{cap}** (`judge.max_competitors`), in the order they are first named.
- **How they're found.** From each source's own brand list plus the `brands.yaml` names matched in the answer text.
  Imported Profound answers list only the brands Profound tracked, so the text match catches the others.
- **Their numbers.** How often the brand is named (from every answer) × its tier mix in the answers where the judge
  scored it. Per topic for the weighted score, using its overall mix in topics where it was scored fewer than 10
  times. Brands scored fewer than 30 times in the period are left out.
- **"est."** A brand scored in fewer than **{est}** of the answers that name it is marked *est.*: its tier mix comes
  from a subset of those answers (older days, or past the per-answer cap), so its numbers are an estimate. Hover a
  number to see its coverage.

#### Docs sites and the docs breakdown
In the brand table, under each brand's name:
- **Its address**: the first non-docs entry in its `domains` in `config/brands.yaml`, path included, so products on
  a shared site stay apart (bing.com/webmasters vs bing.com). Language segments such as `en-us/` are
  dropped. The favicon comes from the same site.
- **docs**: the brand only lists documentation sites in `brands.yaml`, so its address is a docs site.
- **+ docs**: documentation of the brand was cited in the period. Click it to open the breakdown; click again to
  close.

**What counts as a docs page.** The same test as the citation tags: a docs host (`docs.`, `doc.`, `documentation.`,
`developer(s).`, or learn.microsoft.com), or a docs folder in the path (`/docs`, `/doc`, `/documentation`,
`/manual`). So example.com/docs counts as well as docs.example.com.
A docs site is listed when it has at least 5 citations and 1% of the brand's citations in the period. On a docs site
several brands share (one docs host for a vendor's whole product line), each brand shows its own
`brands.yaml` paths there, since only those pages are credited to it. Without cited docs, the tag falls back to the
docs entries in `brands.yaml`.

**The breakdown**, for the period and filters selected:
- **Cites its docs / Doesn't cite its docs**: the answers that mention the brand and that the judge graded, split by
  whether the answer cites one of the brand's docs pages. For each: the number of answers, the tier mix (hover a
  segment for its share) and the share championed or shortlisted.
- **Citations**: the brand's cited docs pages vs its other pages.
- **Its docs**: the docs sites cited, with their share of the brand's citations.

Rates from fewer than 30 answers are greyed out: too few to read much into. Not-mentioned answers and rule-based
grades are left out, so this rate is not the table's recommendation share, which counts every answer. Citing a
brand's docs goes with being recommended; it doesn't show which causes which. The queries are `docs_sites` and
`docs_split` in `trydecoding/metrics.py`.

#### Actions: what to do next (one per answer, most urgent rule wins)
| Priority | Action | When |
|---|---|---|
| 1 | **Fix accuracy** | A claim about you is wrong or outdated. Correct the source pages, docs and schema. |
| 1 | **Fix framing** | Discouraged. Find the page behind the negative framing (outdated page, review, comparison). |
| 2 | **Create video** | Not mentioned and the answer leans on video sources. |
| 2 | **Refresh** | Not mentioned but your page is cited, or Mixed. Make the page state where your product fits, or address the objection. |
| 2 | **Outreach** | Not mentioned and 2+ third-party lists, reviews or forums drive the answer. Get into them. |
| 2 | **Create** | Not mentioned and no page of yours answers the prompt. Create one, covering the fan-out queries. |
| 3 | **Give a reason** | Neutral. Add clear positioning, use cases and comparison content. |
| 3 | **Compete** | Shortlisted. Win head to head: "YourBrand vs …" and "best for…" pages. |
| 4 | **Protect** | Championed. Keep the cited pages fresh and extend to neighbouring prompts. |

Answers not scored yet get *Protect* (named first) or *Compete* (named lower), from position alone.
""")

    elif sec == "Brands":
        st.markdown(f"#### Your names ({own.name})\nAny of these names, in any upper or lower case, counts as a mention of you "
                    "(a link such as github.com/acme/decoding doesn't count). The *Your names* "
                    "filter works on these groups.")
        st.dataframe(pd.DataFrame([{"Group": g, "Names matched": ", ".join(n)} for g, n in own.groups.items()]),
                     hide_index=True, use_container_width=True)
        st.caption("Your domains (for citation share): " + ", ".join(dict.fromkeys(own.domains + cfg.own_domains)))

        def table(bs):
            return pd.DataFrame([{"Brand": b.name, "Also matched as": ", ".join(a for a in b.aliases if a != b.name),
                                  "Domains": ", ".join(b.domains)} for b in bs])

        st.markdown(f"#### Competitors ({len(comps)})\nShown on the Competitors tab, scored by the judge, and their "
                    "pages tagged *competitor* in Citations; their documentation (a `docs.`/`developer.` host, `learn.microsoft.com` or a `/docs/` folder, e.g. `ahrefs.com/docs/`) is tagged *competitor (docs)*.")
        st.dataframe(table(comps), hide_index=True, use_container_width=True)
        st.markdown(f"#### Other tracked brands ({len(others)})\nNot competitors, but counted as brand mentions in "
                    "share of voice (Profound counted them too).")
        st.dataframe(table(others), hide_index=True, use_container_width=True)
        st.info(f"**The \"same brand list\" share of voice uses exactly these {1 + len(comps) + len(others)} brands**: "
                "you, the competitors and the other tracked brands above, found as whole words in the answer text "
                "(case-sensitive, except your own names, which match in any case; links are ignored), for both Profound "
                "and DataForSEO answers. Brands outside this list are shown as "
                "*untracked* in *Brands named*. To add one, edit `config/brands.yaml`, then run "
                "`uv run trydecoding tag-names` and `uv run trydecoding reclassify`.")

    else:
        st.markdown("""
#### Where the data comes from
| | Profound (history) | DataForSEO (from the switch on) |
|---|---|---|
| Answers | Exported JSON, imported once | ChatGPT scraper with web search, every day |
| Brands counted | Profound's tracked brands | DataForSEO's brand entities, plus `brands.yaml` |
| Tiers / accuracy | Scored by the same judge | Scored by the same judge |
| Competitors scored | Profound's list + `brands.yaml` names in the text | DataForSEO's entities + `brands.yaml` names in the text |

Older Profound answers that use one of your names but weren't flagged as a mention by Profound are counted as
mentions, so all sources use the same names.

#### Commands
| Command | What it does |
|---|---|
| `uv run trydecoding daily` | Post today's prompts, collect answers, judge and decide actions, then label why new not-mentioned answers don't name you |
| `uv run trydecoding daily --live --prompts 10` | Quick live test on 10 prompts |
| `uv run trydecoding analyze` | Judge answers not scored yet and refresh actions |
| `uv run trydecoding tag-names` | Re-match your names and brands after editing `brands.yaml` |
| `uv run trydecoding reclassify` | Re-tag stored citations after editing brand domains |
| `uv run trydecoding site-index` | Rebuild the index of your pages used for action target URLs |
| `uv run trydecoding category-mentions` | LLM Mentions for the category head terms (`--dry-run` for the cost) |
| `uv run trydecoding why-label` | Judge labels for why the latest not-mentioned answers don't name you (`--dry-run` for the cost) |
| `uv run trydecoding agent-check` | Run the agent-readiness check and save it |
| `uv run trydecoding dashboard` | Start this dashboard |
""")
        st.markdown("#### Cost (list prices)\nDataForSEO: $0.0012 per prompt × market in the standard queue (up to ~45 min), $0.004 live. A daily budget in `config/settings.yaml` stops runs that would cost more. "
                    + ("The judge scores answers that name you or a competitor (about $0.0022 each with Haiku), up to "
                       f"{cap} competitors per answer." if everywhere else "The judge only scores answers that name you."))
        if con is not None:
            cost_section(st, con, cfg)

def cost_section(st, con, S) -> None:
    """Live cost estimates and actual spend (was the Cost tab)."""
    from trydecoding import cost
    e = cost.estimate()
    st.markdown(f"**DataForSEO ChatGPT scraper** · {e['tasks_per_day']:,} prompt × market runs per day "
                f"({', '.join(f'{k_}: {v_}' for k_, v_ in e['by_region'].items())})")
    est = pd.DataFrame([dict(Mode=m.capitalize(), **{"Per run": v_["per_task"], "Per day": v_["per_day"],
                                                     "Per week": v_["per_week"], "Per month": v_["per_month"],
                                                     "Per year": v_["per_year"]}) for m, v_ in e["modes"].items()])
    st.dataframe(est, hide_index=True, use_container_width=True, column_config={
        c_: st.column_config.NumberColumn(c_, format="$%.2f") for c_ in ["Per day", "Per week", "Per month", "Per year"]
    } | {"Per run": st.column_config.NumberColumn("Per run", format="$%.4f")})
    mode = "priority" if S["dataforseo"]["priority"] == 2 else "standard"
    st.caption(f"Configured mode: **{mode}**. Prices from dataforseo.com/pricing/ai-optimization/llm-scraper.")
    je = cost.judge_estimate(con, e["tasks_per_day"])
    st.markdown(f"**Judge · {je['model']} via Claude Code (effort {je['effort']})** · scores only answers that name you: "
                f"~{je['judged_per_day']:.0f}/day ({je['mention_rate'] * 100:.0f}% of runs)")
    jc = st.columns(4)
    jc[0].metric("Per answer", f"${je['per_answer']:.3f}")
    jc[1].metric("Per day", f"${je['per_day']:.2f}")
    jc[2].metric("Per week", f"${je['per_week']:.2f}")
    jc[3].metric("Per month", f"${je['per_month']:.2f}")
    st.caption("List-price estimate reported by Claude Code. On a Claude subscription seat this uses plan usage "
               "rather than API billing. Capped per run by judge.daily_budget_usd.")
    jspent = con.execute("""SELECT r.run_date AS day, count(*) AS answers_judged, sum(j.cost) AS cost
                            FROM judgments j JOIN runs r USING (run_id) WHERE j.cost IS NOT NULL
                            GROUP BY 1 ORDER BY 1 DESC LIMIT 30""").fetchdf()
    if not jspent.empty:
        st.dataframe(jspent, hide_index=True, use_container_width=True,
                     column_config={"cost": st.column_config.NumberColumn("Judge cost", format="$%.2f")})
    spent = con.execute("""SELECT date_trunc('week', run_date)::DATE AS week, count(*) AS runs,
                           count(*) FILTER (status='done') AS done, count(*) FILTER (status='failed') AS failed,
                           sum(cost) AS cost FROM tasks GROUP BY 1 ORDER BY 1 DESC""").fetchdf()
    st.markdown("**Actual DataForSEO spend, by week**")
    if spent.empty:
        st.caption("No DataForSEO runs yet.")
    else:
        st.dataframe(spent, hide_index=True, use_container_width=True,
                     column_config={"cost": st.column_config.NumberColumn("Cost", format="$%.2f")})
