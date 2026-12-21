"""Bilingual SEO hreflang mapping, injection, and verification helpers."""

from __future__ import annotations

import pathlib
import re

BASE_URL = "https://postgresql-cluster.lightpath.fr"
ALT_LINK_RX = re.compile(
    r'\n?[ \t]*<link\b(?=[^>]*\brel=["\']alternate["\'])'
    r'(?=[^>]*\bhreflang=["\'](en|fr|x-default)["\'])[^>]*>',
    re.I,
)
ALT_HREF_RX = re.compile(r'href=["\']([^"\']+)["\']', re.I)
ALT_LANG_RX = re.compile(r'hreflang=["\']([^"\']+)["\']', re.I)
CHAP_RX = re.compile(r"^(?:fr/)?(?:en|fr)/(\d+[a-z]?)_[^/]+/index\.html$")
EXPLICIT_PAIRS = (
    ("index.html", "fr/index.html"),
    ("overview-en/index.html", "fr/overview-fr/index.html"),
    ("en/01-tutorials/index.html", "fr/fr/01-tutoriels/index.html"),
    ("en/01-tutorials/01-first-docker-poc-lab/index.html", "fr/fr/01-tutoriels/01-premier-lab-poc-docker/index.html"),
    ("en/01-tutorials/02-pgbench-sysbench-lab/index.html", "fr/fr/01-tutoriels/02-lab-benchmarks-pgbench-sysbench/index.html"),
    ("en/02-how-to-guides/index.html", "fr/fr/02-guides-pratiques/index.html"),
    ("en/02-how-to-guides/01-run-topology-benchmarks/index.html", "fr/fr/02-guides-pratiques/01-executer-benchmarks-topologies/index.html"),
    ("en/02-how-to-guides/02-verify-limits-and-hygiene/index.html", "fr/fr/02-guides-pratiques/02-verifier-limites-et-hygiene/index.html"),
    ("en/04-explanation/index.html", "fr/fr/04-explications/index.html"),
)


def rel_to_url(rel: str) -> str:
    """Convert a site-relative HTML path to its canonical HTTPS URL."""
    if rel == "index.html":
        return f"{BASE_URL}/"
    if rel.endswith("/index.html"):
        return f"{BASE_URL}/{rel[:-10]}"
    return f"{BASE_URL}/{rel}"


def url_to_rel(url: str) -> str | None:
    """Resolve a canonical site URL back to its site-relative HTML path."""
    if not url.startswith(BASE_URL + "/"):
        return None
    tail = url[len(BASE_URL) + 1 :]
    if not tail:
        return "index.html"
    return f"{tail}index.html" if tail.endswith("/") else tail


def build_bilingual_map(all_html: set[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Build verified EN <-> FR page mappings from built HTML files on disk."""
    en_to_fr: dict[str, str] = {}
    fr_chaps = {m.group(1): p for p in all_html if p.startswith("fr/fr/") and (m := CHAP_RX.match(p))}
    for en_p, fr_p in EXPLICIT_PAIRS:
        if en_p in all_html and fr_p in all_html:
            en_to_fr[en_p] = fr_p
    for p in sorted(all_html):
        if p.startswith("fr/") or p in {"404.html", "dashboard/index.html"} or p in en_to_fr:
            continue
        for cand in (
            f"fr/{p}",
            f"fr/fr/{p[3:]}" if p.startswith("en/") else "",
            fr_chaps[m.group(1)] if (m := CHAP_RX.match(p)) and m.group(1) in fr_chaps else "",
        ):
            if cand and cand in all_html:
                en_to_fr[p] = cand
                break
    return en_to_fr, {v: k for k, v in en_to_fr.items()}


def rewrite_bilingual_hreflang(out_dir: pathlib.Path) -> None:
    """Rewrite hreflang alternate links per page using verified EN/FR targets."""
    all_html = {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*.html")}
    en_to_fr, fr_to_en = build_bilingual_map(all_html)
    for rel in sorted(all_html):
        path = out_dir / rel
        html = path.read_text(encoding="utf-8", errors="ignore")
        if not ALT_LINK_RX.search(html):
            continue
        cleaned = ALT_LINK_RX.sub("", html)
        if rel in {"404.html", "fr/404.html"}:
            path.write_text(cleaned, encoding="utf-8", newline="\n")
            continue
        en_rel, fr_rel = (fr_to_en.get(rel), rel) if rel.startswith("fr/") else (rel, en_to_fr.get(rel))
        tags = []
        if en_rel:
            tags.append(f'    <link rel="alternate" href="{rel_to_url(en_rel)}" hreflang="en">')
        if fr_rel:
            tags.append(f'    <link rel="alternate" href="{rel_to_url(fr_rel)}" hreflang="fr">')
        if en_rel:
            tags.append(f'    <link rel="alternate" href="{rel_to_url(en_rel)}" hreflang="x-default">')
        block = "\n" + "\n".join(tags) + "\n"
        anchor = '    <link rel="icon"' if '    <link rel="icon"' in cleaned else "</head>"
        path.write_text(cleaned.replace(anchor, block + anchor, 1), encoding="utf-8", newline="\n")


def verify_bilingual_hreflang(out_dir: pathlib.Path, pos: str, html_txt: str) -> list[str]:
    """Validate <link rel='alternate' hreflang='...'> targets inside one HTML page."""
    errs: list[str] = []
    for tag_m in ALT_LINK_RX.finditer(html_txt):
        tag = tag_m.group(0)
        hm, lm = ALT_HREF_RX.search(tag), ALT_LANG_RX.search(tag)
        if not hm or not lm:
            continue
        href, lg = hm.group(1), lm.group(1)
        t_rel = url_to_rel(href)
        if not t_rel or not (out_dir / t_rel).is_file():
            errs.append(f"Broken hreflang={lg} target in {pos}: {href}")
        elif pos not in {"index.html", "fr/index.html"} and t_rel in {"index.html", "fr/index.html"}:
            errs.append(f"Subpage {pos} hreflang={lg} points to root: {href}")
    return errs
