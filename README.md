<picture>
  <source media="(prefers-color-scheme: dark)" srcset="dashboard/brand/logo-white.svg">
  <img src="dashboard/brand/logo.svg" alt="Decoding" width="222">
</picture>

# Decoding AI Visibility tracking & optimization

**Open-source AI visibility tracking and optimization.** [trydecoding.com](https://trydecoding.com)

See who ChatGPT recommends to your B2B buyers. Decoding tracks how ChatGPT answers the prompts they ask: whether you're named, where you rank against
competitors, which sources get cited, how you're framed, and what to do about it.

> The `config/` folder ships with an **example** setup: Decoding tracking itself against other AI visibility tools
> (Profound, Peec AI, Otterly.AI, Semrush, Ahrefs …). Replace the brand, domains, competitors, facts, positioning
> and prompts with your own before your first run.

Every day, each prompt in `config/prompts.csv` is asked to ChatGPT (with web search on) through the
[DataForSEO ChatGPT LLM Scraper](https://dataforseo.com/apis/ai-optimization-api/llm-scraper-api). Each answer comes
back with its text, the sources ChatGPT cited and the searches it ran. Decoding stores everything in DuckDB on your
machine, scores tier and accuracy with Claude through your local Claude Code CLI, and shows it in a local Streamlit
dashboard. The DataForSEO login lives in the macOS Keychain, and there are no env files.

Decoding is built to **start from scratch**: write your prompts, run it, and your history builds up from day one.
If you already use Profound, you can bring your history with you (see
[Migrating from Profound](#migrating-from-profound-optional)), but you don't need to.

## Metrics

| Metric | Definition | How it's measured |
|---|---|---|
| Visibility | Share of answers that name you | Your names (`brands.yaml`) found in each DataForSEO answer |
| Share of voice | Your mentions / all brand mentions | Brands in `brands.yaml` found in the answer text, plus the brand entities DataForSEO detects |
| Avg. position | Your rank among brands named (1 = first) | Order in which brands first appear in the answer |
| Citation share | Citations to `own_domains` / all citations | Sources DataForSEO returns with each answer |
| Mentioned / position | Per answer | Same matching as above, per answer |
| Recommendation tier | Championed › Shortlisted › Neutral › Mixed › Discouraged › Not mentioned, with a quote, for you and up to 15 competitors | Claude judge (Claude Code CLI, or Ollama) |
| Accuracy | Each claim about you, checked against `config/facts.yaml` | Claude judge |
| Citations | Domain, URL, rank, kind (own, competitor, docs, listicle/comparison, review, community, news, video) | DataForSEO sources, tagged with `brands.yaml` domains |
| Fan-out queries | Searches ChatGPT ran to build the answer | DataForSEO |
| Actions | Tier → Protect / Compete / Give a reason / Refresh / Fix framing / Fix accuracy / Outreach / Create | Rules in `trydecoding/actions.py` |

## Setup

```bash
uv sync
uv run trydecoding creds set          # DataForSEO API login + password -> macOS Keychain
uv run trydecoding check-api          # free call: checks credentials and that the tracked markets (US, en) are supported
```

The judge (tier and accuracy) runs `claude -p --model claude-haiku-5-5` headless, with no tools and with
structured JSON output, using your Claude Code sign-in. Only answers that name you are sent, unless
you turn on `judge.competitors_everywhere` to also score answers that only name competitors. Measured cost is about $0.0022 per answer at
list price (on a Claude subscription seat it uses plan usage instead). Haiku agreed with Opus on 23 of 24 test
answers. `judge.concurrency` sets how many run at once; `judge.daily_budget_usd` caps each run (0 = no cap).
To switch to a local open-source model, set `judge.provider: ollama`.

Markets: the example tracks the United States. Add more in `config/settings.yaml` (each multiplies the cost).
DataForSEO costs about $0.0012 per prompt on the standard queue and $0.004 live; `uv run trydecoding estimate` shows yours.

```bash
uv run trydecoding analyze --limit-judged 5   # judge 5 answers to check quality and cost
```

## Set it up with an AI agent

An AI coding agent such as Claude Code can do most of the setup. These are the steps it follows, also published in
[llms.txt](https://trydecoding.com/llms.txt) and the [Getting started](https://trydecoding.com/docs/getting-started/) docs.

<!-- agent-setup: the same steps as trydecoding.com/llms.txt; the site build updates them -->

An agent with a terminal on the user's Mac can do most of the setup. Free steps can run straight away. Ask the user before anything marked paid, and never handle their DataForSEO password.

1. Check requirements: macOS, Python 3.11 or later, and uv (`uv --version`). Optional: the Claude Code CLI, signed in, or Ollama, for scoring tiers and accuracy.
2. Install (free): `git clone https://github.com/cristiangguasch/trydecoding-com && cd trydecoding-com && uv sync`
3. Ask the user to run `uv run trydecoding creds set` themselves. It asks for their DataForSEO API login and password and saves them in the macOS Keychain. Don't type or store the password for them. The user needs a DataForSEO account with credit; the minimum top-up is $50.
4. Check the login (free): `uv run trydecoding check-api`
5. Replace the example config, which tracks Decoding itself:

   - `config/settings.yaml`: set `own_brand`, `own_domains` and `own_description`.
   - `config/brands.yaml`: the user's brand with every spelling, then competitors with `competitor: true`, their aliases and domains.
   - `config/prompts.csv`: one buyer question per row. Columns: `prompt_id` (the first 10 characters of the SHA-1 of the prompt text), `topic`, `tags`, `en_regions` (markets from `settings.yaml`, separated by `|`), `active` (`true`) and `text_en`.
   - Optional: `config/facts.yaml` with facts about the user's product, used to check what ChatGPT claims.
6. Show the cost (free): `uv run trydecoding estimate`
7. Paid, ask first: `uv run trydecoding daily --prompts 10 --live` runs ten prompts for about $0.04 in about two minutes.
8. Open the dashboard (free): `uv run trydecoding dashboard`, at http://localhost:8501
9. Ask first, because it adds a daily job to the user's Mac and spends money each day: `uv run trydecoding schedule install --at 06:00`

Spending limits: `dataforseo.daily_budget_usd` in `config/settings.yaml` (default $5) stops any run that would cost more.

<!-- /agent-setup -->

## Daily use

```bash
uv run trydecoding estimate           # cost per day / week / month
uv run trydecoding run --limit 10     # small paid test (10 tasks, about $0.01)
uv run trydecoding collect --wait     # standard queue returns results within about 45 min
uv run trydecoding analyze            # mentions are already done; this adds tier, accuracy, actions
uv run trydecoding dashboard          # http://localhost:8501
uv run trydecoding daily              # run + collect + analyze: what the schedule runs
uv run trydecoding daily --prompts 10 --live   # test: first 10 prompts, live mode (answers in ~2 min, $0.004 each)
# The dashboard's Run button does the same: Standard queue or Live, a 10-prompt test or all prompts.
uv run trydecoding schedule install --at 06:00   # macOS launchd job, log in data/daily.log
```

## Migrating from Profound (optional)

Most people start from scratch and can skip this. If you're moving from Profound and want to keep your history,
import it once before (or after) your first run:

1. **Export your data from Profound.** Ask for the raw answer-level export *with citations* in JSON: every answer
   for every prompt, not the aggregated dashboard numbers. If you can't find it in the app, your Profound account
   team can provide it. The file can be large (gigabytes); it's streamed, never loaded whole.

   Decoding expects one JSON object with a `data` list, one item per answer, with these fields:
   `run_id`, `date`, `platform`, `prompt`, `topic`, `tags`, `region`, `response`, `mentioned?` (`Yes`/`No`),
   `position` (e.g. `#2`), `mentions` (comma-separated brand names), `search_queries`, and `citation_1`,
   `citation_2`, … (one URL each).

2. **Match your brands.** Use the same brand names as Profound for the keys in `config/brands.yaml` (yours and your
   competitors'), so share of voice lines up before and after the switch.

3. **Add your Profound prompts to `config/prompts.csv`** with the exact same text, so new answers continue each
   prompt's history. A prompt's `prompt_id` is the first 10 characters of the SHA-1 of its text:

   ```bash
   python3 -c 'import hashlib,sys; print(hashlib.sha1(sys.argv[1].strip().encode()).hexdigest()[:10])' "Your prompt text"
   ```

4. **Import, then tidy up:**

   ```bash
   uv run trydecoding import-profound profound_export.json   # ChatGPT rows only; add --platform for others
   uv run trydecoding tag-names          # find which of your names each imported answer uses
   uv run trydecoding recount-mentions   # answers that use your names but Profound didn't count as mentions
   uv run trydecoding analyze --no-judge # tiers and actions for the imported answers (free)
   ```

Imported answers keep Profound's own mention and position values. The first DataForSEO run records the
**tracking change date**: every chart marks it, and the sidebar lists each source's date range, so you can see where
Profound history ends and Decoding's begins. Keep the export file out of git (`.gitignore` already ignores
`profound*.json` and `data/`).

## Config (`config/`)

- `settings.yaml`: markets, own brand and domains, queue priority, DataForSEO budget cap, judge model, effort, parallelism and budget.
- `prompts.csv`: the prompts you track, with the markets each runs in. Set `active` to false to pause a prompt.
- `brands.yaml`: canonical brand names, their aliases (to find mentions in answers) and their
  domains (to tag citations: `app.semrush.com` counts as a Semrush competitor page, and a path entry such as
  `ahrefs.com/brand-radar` credits the more specific brand). After editing, run `uv run trydecoding reclassify`
  (re-tags stored citations in about 1 s) and `uv run trydecoding analyze --rescore --no-judge` (refreshes actions). If you
  changed aliases, also run `uv run trydecoding reparse` for the DataForSEO rows.
  After adding brands, `uv run python scripts/fetch_favicons.py` downloads their icons (from Google's favicon service)
  for the Overview's brand table; without them it shows initials.
- `facts.yaml`: the ground truth for accuracy checks. **Have product marketing review it.**

Raw DataForSEO responses are kept in `data/raw/<date>/<task>.json.gz`, so you can re-score them without paying again.

## License

MIT. See [LICENSE](LICENSE).

Built and maintained at [trydecoding.com](https://trydecoding.com).
