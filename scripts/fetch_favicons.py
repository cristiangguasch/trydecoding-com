"""Downloads a favicon for every brand in config/brands.yaml into dashboard/favicons/<domain>.<png|ico|gif|jpg|webp>.

The dashboard shows them next to brand names from these local files (inlined into the page), so it never calls
Google while you browse. Source: Google's favicon service, https://www.google.com/s2/favicons?domain=<d>&sz=64.
The domain is the host of the brand's page (Brand.page: its first `domains` entry that isn't a docs site, so
a brand with example.com and docs.example.com gets example.com's icon).
A brand with no domain, or one Google has no icon for (it answers 404 with a generic globe), gets none and keeps
its initials. Existing files are kept unless you pass --force.

Run:  uv run python scripts/fetch_favicons.py [--force]      (after adding brands to config/brands.yaml)
"""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trydecoding import config  # noqa: E402

OUT = config.ROOT / "dashboard" / "favicons"
URL = "https://www.google.com/s2/favicons?domain={domain}&sz={size}"
SIZE = 64
# Image types accepted, by their first bytes (Google sometimes passes on a site's own .ico, .gif or .jpg).
MAGIC = {b"\x89PNG\r\n\x1a\n": "png", b"\x00\x00\x01\x00": "ico", b"GIF8": "gif", b"\xff\xd8\xff": "jpg"}


def image_type(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return next((ext for magic, ext in MAGIC.items() if data.startswith(magic)), None)


def icon_path(domain: str) -> Path | None:
    """The saved icon for a domain, whatever its type."""
    return next(iter(sorted(OUT.glob(f"{domain}.*"))), None)


def domain_of(brand) -> str | None:
    return brand.page_host


def main(force: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    got, kept, missing = 0, 0, []
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "favicon-fetch/1.0"}) as http:
        for b in config.load().brands:
            d = domain_of(b)
            if not d:
                missing.append(f"{b.name} (no domain)")
                continue
            if icon_path(d) and not force:
                kept += 1
                continue
            r = http.get(URL.format(domain=d, size=SIZE))
            ext = image_type(r.content) if r.status_code == 200 else None  # 404 = Google's generic globe
            if not ext:
                missing.append(f"{b.name} ({d}: HTTP {r.status_code}, {r.headers.get('content-type', '?')})")
                continue
            for old in OUT.glob(f"{d}.*"):
                old.unlink()
            (OUT / f"{d}.{ext}").write_bytes(r.content)
            got += 1
            print(f"  {b.name}: {d}.{ext} ({len(r.content):,} bytes)")
    print(f"downloaded {got}, kept {kept}, none for {len(missing)}" + (": " + "; ".join(missing) if missing else ""))


if __name__ == "__main__":
    main(force="--force" in sys.argv)
