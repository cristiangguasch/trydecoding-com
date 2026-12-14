"""Tier -> action rules, from the post's "what to do at each tier" mapping."""
from __future__ import annotations


def decide(tier: str, position: int | None, citations: list[dict], fanout: list[str],
           ahead: list[str], bad_claims: list[dict], quote: str = "") -> tuple[str, str, int]:
    """Returns (action, detail, priority 1-4)."""
    third = [c for c in citations if not c["is_own"]]
    lists = [c["domain"] for c in third if c["kind"] in ("listicle/comparison", "review", "community", "news")]
    own_cited = any(c["is_own"] for c in citations)
    videos = [c for c in citations if c["kind"] == "video"]
    fq = "; ".join(fanout[:3])

    if bad_claims:
        c = bad_claims[0]
        return ("Fix accuracy",
                f"AI says: \"{c['claim']}\" ({c['verdict']}). Correct it on the source pages and in docs/schema.", 1)
    if tier == "discouraged":
        return ("Fix framing",
                f"AI steers people away (\"{quote}\"). Find the source of the negative framing (outdated page, review, "
                f"competitor comparison) among: {', '.join(sorted(set(c['domain'] for c in third))[:4]) or 'no citations'}.", 1)
    if tier == "not_mentioned":
        if videos:
            return ("Create video", f"Answer leans on video ({videos[0]['domain']}). Publish a video answering the prompt.", 2)
        if own_cited:
            return ("Refresh", "Your page is cited but you aren't named. Make the page state where your product fits, explicitly.", 2)
        if len(lists) >= 2:
            uniq = list(dict.fromkeys(lists))[:4]
            return ("Outreach", f"Third-party lists/reviews drive this answer: {', '.join(uniq)}. Earn a place in them.", 2)
        return ("Create", "No page of yours answers this. Create one" + (f" covering: {fq}" if fq else "") + ".", 2)
    if tier == "mixed":
        return ("Refresh", f"Positives and negatives together (\"{quote}\"). Address the objection and add proof.", 2)
    if tier == "neutral":
        return ("Give a reason", "Mentioned without a stance. Add clear positioning, use cases and comparison content.", 3)
    if tier == "shortlisted":
        vs = f" vs {', '.join(ahead[:2])}" if ahead else ""
        return ("Compete", f"One of several options. Win head to head: 'YourBrand{vs}' and 'best for' pages.", 3)
    if tier == "championed":
        return ("Protect", "Championed. Keep the cited pages fresh and extend to neighbouring prompts.", 4)
    # unscored (no judge): fall back on position
    if position == 1:
        return ("Protect", "Named first (position-based; tier not scored).", 4)
    vs = f" vs {', '.join(ahead[:2])}" if ahead else ""
    return ("Compete", f"Named at #{position}{vs} (position-based; tier not scored).", 3)
