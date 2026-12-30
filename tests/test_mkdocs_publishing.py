"""Unit and conditional integration tests for MkDocs publishing and IONOS CI."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_mkdocs  # noqa: E402
import mkdocs_hooks  # noqa: E402


class _MkDocsLoader(yaml.SafeLoader):
    """YAML SafeLoader accepting PyMdownx !!python/name: tags."""


_MkDocsLoader.add_multi_constructor(
    "tag:yaml.org,2002:python/name:",
    lambda loader, suffix, node: f"python/name:{suffix}",
)


def _flat_nav(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [p for item in node for p in _flat_nav(item)]
    if isinstance(node, dict):
        return [p for val in node.values() for p in _flat_nav(val)]
    return []


class TestMkDocsPublishing(unittest.TestCase):
    """Validate MkDocs config, hooks, IONOS site builder, workflow, and Makefile."""

    def test_mkdocs_yml_and_assets(self) -> None:
        loader = _MkDocsLoader((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        try:
            cfg = loader.get_single_data()
        finally:
            loader.dispose()
        self.assertEqual(cfg["site_url"], "https://postgresql-cluster.lightpath.fr/")
        self.assertEqual(cfg["repo_name"], "jmrenouard/ClusterPostgreSQL-Series")
        self.assertEqual(cfg["theme"]["name"], "material")
        self.assertIn("scripts/mkdocs_hooks.py", cfg["hooks"])
        self.assertIn("stylesheets/extra.css", cfg["extra_css"])
        self.assertIn("javascripts/katex.js", cfg["extra_javascript"])
        nav = _flat_nav(cfg["nav"])
        self.assertGreaterEqual(len(nav), 36)
        for req in (
            "index.md",
            "overview-en.md",
            "stacks-overview.md",
            "dashboard/index.html",
            "en/14_transparent_data_encryption_tde.md",
            "en/15_postgresql_19_clustering_and_benchmarks.md",
            "en/solutions/pg19_native_clustering.md",
        ):
            self.assertIn(req, nav)
        self.assertIn("16 Compose Stacks", (ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        self.assertIn("09 Methodology & 14 Charts", (ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        self.assertFalse(any(p == "overview-fr.md" or p.startswith("fr/") for p in nav))
        self.assertIn("fr/", cfg["exclude_docs"])
        self.assertEqual({a["lang"] for a in cfg["extra"]["alternate"]}, {"en", "fr"})
        for p in (ROOT / "requirements-docs.txt", ROOT / "docs/javascripts/katex.js", ROOT / "docs/stylesheets/extra.css"):
            self.assertTrue(p.is_file(), f"Missing {p}")
        self.assertIn("site/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
        fr = _MkDocsLoader((ROOT / "mkdocs.fr.yml").read_text(encoding="utf-8")).get_single_data()
        fn = _flat_nav(fr["nav"])
        self.assertEqual((fr["theme"]["language"], {a["lang"] for a in fr["extra"]["alternate"]}), ("fr", {"en", "fr"}))
        self.assertTrue("en/" in fr["exclude_docs"] and len(fn) >= 36 and {"index.md", "overview-fr.md", "fr/14_chiffrement_transparent_tde.md", "fr/15_clustering_postgresql_19_et_benchmarks.md", "fr/solutions/pg19_native_clustering.md"}.issubset(fn))
        self.assertFalse(any(p == "overview-en.md" or p.startswith("en/") for p in fn))
        fr_idx = (ROOT / "docs/fr/index.md").read_text(encoding="utf-8")
        self.assertGreaterEqual(len(re.findall(r"^##\s+\S", fr_idx, re.M)), 4)

    def test_hooks_alerts_links_and_gfm_slugify(self) -> None:
        self.assertEqual(
            mkdocs_hooks.gfm_slugify("Chart 03 — Concurrency Scalability Sweep (G_conc_c1..c32, log10)"),
            "chart-03--concurrency-scalability-sweep-g_conc_c1c32-log10",
        )
        alerts = mkdocs_hooks.convert_github_alerts("> [!WARNING]\n> Guard.\n```\n> [!NOTE]\n> Keep.\n```\n")
        self.assertIn("!!! warning", alerts)
        self.assertIn("> [!NOTE]", alerts.split("```", 1)[1])

        rew = mkdocs_hooks.rewrite_relative_links(
            "[EN](../../README.md) [FR](../fr/14_chiffrement_transparent_tde.md) [Img](../../assets/a.png) `[Code](../../README.md)`",
            "en/06_empirical_test_and_benchmark_results.md",
            docs_dir=ROOT / "docs",
        )
        self.assertIn("](../overview-en.md)", rew)
        self.assertIn("](/fr/fr/14_chiffrement_transparent_tde/)", rew)
        self.assertIn("](../assets/a.png)", rew)
        self.assertIn("`[Code](../../README.md)`", rew)
        fr_rew = mkdocs_hooks.rewrite_relative_links(
            "[EN](../en/14_transparent_data_encryption_tde.md)",
            "fr/14_chiffrement_transparent_tde.md",
            docs_dir=ROOT / "docs",
            lang="fr",
        )
        self.assertIn("](/en/14_transparent_data_encryption_tde/)", fr_rew)
        ov = mkdocs_hooks.rewrite_relative_links('<img src="assets/logo.png">', "overview-en.md", docs_dir=ROOT / "docs")
        self.assertIn('src="../assets/logo.png"', ov)
        stk = mkdocs_hooks.rewrite_relative_links("[Sub](../env/multi-db-docker-env)", "stacks-overview.md", docs_dir=ROOT / "docs")
        self.assertIn("/tree/main/env/multi-db-docker-env)", stk)

    def test_cloudflare_beacon_token_hook(self) -> None:
        for name in ("mkdocs.yml", "mkdocs.fr.yml"):
            c = _MkDocsLoader((ROOT / name).read_text(encoding="utf-8")).get_single_data()
            self.assertEqual((c["theme"]["custom_dir"], "scripts/mkdocs_hooks.py" in c["hooks"]), ("overrides", True))
        tok = mkdocs_hooks.DEFAULT_CF_BEACON_TOKEN
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CF_BEACON_TOKEN", None)
            ns, cfg = types.SimpleNamespace(extra=None, mdx_configs={}), {"extra": {"alternate": ["en"]}}
            self.assertEqual((mkdocs_hooks.on_config(ns).extra["cf_beacon_token"], mkdocs_hooks.on_config(cfg)["extra"]), (tok, {"alternate": ["en"], "cf_beacon_token": tok}))
        custom = "0123456789abcdef0123456789abcdef"
        with mock.patch.dict(os.environ, {"CF_BEACON_TOKEN": f"  {custom.upper()}  "}):
            self.assertEqual(mkdocs_hooks._resolve_cf_beacon_token(), custom)
        for bad in ("", "   ", "invalid", "a" * 31, "a" * 33, "g" * 32, tok + '"}'):
            with mock.patch.dict(os.environ, {"CF_BEACON_TOKEN": bad}):
                self.assertEqual(mkdocs_hooks._resolve_cf_beacon_token(), "")

    def test_build_mkdocs_htaccess_and_negative_guards(self) -> None:
        self.assertIn("robots.txt", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("llms.txt", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("BingSiteAuth.xml", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("Sitemap: https://postgresql-cluster.lightpath.fr/sitemap.xml", build_mkdocs.render_robots_txt())
        self.assertIn("16 Docker Compose Stacks", build_mkdocs.render_llms_txt())
        self.assertIn("20 Architecture Sheets", build_mkdocs.render_llms_txt())
        self.assertIn("PG 18.6/19.0", build_mkdocs.render_llms_txt())
        self.assertIn("en/15_postgresql_19_clustering_and_benchmarks/index.html", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("fr/fr/solutions/pg19_native_clustering/index.html", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("en/16_native_bidirectional_logical_replication/index.html", build_mkdocs.REQUIRED_SITE_FILES)
        self.assertIn("26999CE6D22B64092F4F3CB9159AC386", build_mkdocs.render_bing_site_auth())
        ht = build_mkdocs.render_htaccess()
        for tok in ("Options -Indexes", "DirectoryIndex index.html", "ErrorDocument 404 /404.html", "RewriteEngine On", "R=301", "RewriteRule ^overview-fr/?$ /fr/overview-fr/ [R=301,L]"):
            self.assertIn(tok, ht)
        with self.assertRaises(ValueError):
            build_mkdocs.build_mkdocs_site(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "site"
            out.mkdir()
            for req in build_mkdocs.REQUIRED_SITE_FILES:
                p = out / req
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("<html></html>" if req.endswith(".html") else "", encoding="utf-8")
            (out / ".htaccess").write_text(ht, encoding="utf-8")
            self.assertEqual(build_mkdocs.verify_mkdocs_site(out), [])

            (out / "overview-fr").mkdir()
            (out / "overview-fr/index.html").write_text("<html></html>", encoding="utf-8")
            self.assertTrue(any("Unexpected FR artifact" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            shutil.rmtree(out / "overview-fr")

            (out / "fr/overview-en").mkdir()
            (out / "fr/overview-en/index.html").write_text("<html></html>", encoding="utf-8")
            self.assertTrue(any("Unexpected EN artifact" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            shutil.rmtree(out / "fr/overview-en")

            (out / "index.html").write_text('<html lang="fr"></html>', encoding="utf-8")
            self.assertTrue(any('Expected <html lang="en">' in e for e in build_mkdocs.verify_mkdocs_site(out)))
            (out / "index.html").write_text("<html></html>", encoding="utf-8")

            (out / ".htaccess").unlink()
            self.assertTrue(any(".htaccess" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            (out / ".htaccess").write_text(ht, encoding="utf-8")

            (out / "index.html").write_text('<a href="missing.html">x</a>', encoding="utf-8")
            self.assertTrue(any("Broken local ref" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            (out / "index.html").write_text("<html></html>", encoding="utf-8")

            (out / ".agents").mkdir()
            (out / ".agents/secret.txt").write_text("x", encoding="utf-8")
            self.assertTrue(any("Forbidden repository artifact" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            shutil.rmtree(out / ".agents")

            (out / "leak.js").write_text("// " + "gh" + "p_" + ("A" * 20), encoding="utf-8")
            self.assertTrue(any("Hygiene violation" in e for e in build_mkdocs.verify_mkdocs_site(out)))
            (out / "leak.js").unlink()

            (out / "en/only-en").mkdir(parents=True, exist_ok=True)
            b = "https://postgresql-cluster.lightpath.fr"
            (out / "en/only-en/index.html").write_text(f'<head><link rel="alternate" href="{b}/" hreflang="en"><link rel="alternate" href="{b}/fr/" hreflang="fr"><link rel="icon" href="x.png"></head>', encoding="utf-8")
            (out / "404.html").write_text(f'<head><link rel="alternate" href="{b}/" hreflang="en"></head>', encoding="utf-8")
            build_mkdocs.rewrite_bilingual_hreflang(out)
            untr = (out / "en/only-en/index.html").read_text(encoding="utf-8")
            self.assertIn(f'href="{b}/en/only-en/" hreflang="en"', untr)
            self.assertNotIn('hreflang="fr"', untr)
            self.assertNotIn("hreflang", (out / "404.html").read_text(encoding="utf-8"))
            (out / "en/only-en/index.html").write_text(f'<head><link rel="alternate" href="{b}/" hreflang="en"></head>', encoding="utf-8")
            self.assertTrue(any("points to root" in e for e in build_mkdocs.verify_mkdocs_site(out)))

    def test_workflow_and_makefile_wiring(self) -> None:
        wf_path = ROOT / ".github/workflows/docs-publish.yml"
        wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        tr = wf.get("on") if "on" in wf else wf.get(True)
        self.assertEqual(tr["push"]["branches"], ["main"])
        self.assertEqual(tr["pull_request"]["branches"], ["main"])
        self.assertIs(tr["workflow_dispatch"]["inputs"]["deploy"]["default"], True)
        self.assertEqual(set(wf["jobs"]), {"verify-and-build", "deploy-ionos"})
        raw_wf = wf_path.read_text(encoding="utf-8")
        for tok in (
            "build_mkdocs.py --out site --strict --check",
            "actions/upload-artifact@v4",
            "include-hidden-files: true",
            "wlixcc/SFTP-Deploy-Action@v1.2.6",
            "secrets.IONOS_FTP_SERVER",
            "secrets.IONOS_FTP_USERNAME",
            "secrets.IONOS_FTP_PASSWORD",
            "secrets.IONOS_FTP_PORT",
            "secrets.IONOS_REMOTE_PATH",
            "https://postgresql-cluster.lightpath.fr/",
        ):
            self.assertIn(tok, raw_wf)
        mk = (ROOT / "Makefile").read_text(encoding="utf-8")
        for tok in ("docs-build:", "docs-check:", "scripts/build_mkdocs.py", "rm -rf _site site"):
            self.assertIn(tok, mk)

    def test_conditional_strict_mkdocs_build(self) -> None:
        mk_bin = shutil.which("mkdocs")
        if not mk_bin:
            self.skipTest("mkdocs executable not installed on PATH")
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "site"
            st = build_mkdocs.build_mkdocs_site(out, strict=True, mkdocs_bin=mk_bin)
            self.assertGreater(st["files"], 100)
            self.assertIn('lang="en"', (out / "index.html").read_text(encoding="utf-8")[:512])
            self.assertIn('lang="fr"', (out / "fr/index.html").read_text(encoding="utf-8")[:512])
            en_home = (out / "index.html").read_text(encoding="utf-8")
            fr_home = (out / "fr/index.html").read_text(encoding="utf-8")
            beacon = '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon=\'{"token": "758fa4af4a654a5cb95379c949f0d689"}\'></script>'
            self.assertTrue(beacon in en_home and beacon in fr_home)
            self.assertIn("<title>ClusterPostgreSQL-Series: PostgreSQL HA and Multi-Master</title>", en_home)
            self.assertIn("<title>ClusterPostgreSQL-Series : Clustering PostgreSQL and HA</title>", fr_home)
            for tok in (
                'href="https://postgresql-cluster.lightpath.fr/" hreflang="en"',
                'href="https://postgresql-cluster.lightpath.fr/fr/" hreflang="fr"',
                'href="https://postgresql-cluster.lightpath.fr/" hreflang="x-default"',
                'property="og:title"',
                'name="twitter:card"',
                '"SoftwareSourceCode"',
            ):
                self.assertIn(tok, en_home)
            self.assertIn('"TechArticle"', (out / "en/01_executive_summary_and_taxonomy/index.html").read_text(encoding="utf-8"))
            b = "https://postgresql-cluster.lightpath.fr"
            for en_r, fr_r, en_u, fr_u in (
                ("ACTION_LOGBOOK/index.html", "fr/ACTION_LOGBOOK/index.html", f"{b}/ACTION_LOGBOOK/", f"{b}/fr/ACTION_LOGBOOK/"),
                ("en/01_executive_summary_and_taxonomy/index.html", "fr/fr/01_synthese_et_taxonomie/index.html", f"{b}/en/01_executive_summary_and_taxonomy/", f"{b}/fr/fr/01_synthese_et_taxonomie/"),
                ("en/15_postgresql_19_clustering_and_benchmarks/index.html", "fr/fr/15_clustering_postgresql_19_et_benchmarks/index.html", f"{b}/en/15_postgresql_19_clustering_and_benchmarks/", f"{b}/fr/fr/15_clustering_postgresql_19_et_benchmarks/"),
                ("en/16_native_bidirectional_logical_replication/index.html", "fr/fr/16_replication_logique_bidirectionnelle_native/index.html", f"{b}/en/16_native_bidirectional_logical_replication/", f"{b}/fr/fr/16_replication_logique_bidirectionnelle_native/"),
                ("en/solutions/yt_cluster_lite/index.html", "fr/fr/solutions/yt_cluster_lite/index.html", f"{b}/en/solutions/yt_cluster_lite/", f"{b}/fr/fr/solutions/yt_cluster_lite/"),
                ("en/solutions/pg19_native_clustering/index.html", "fr/fr/solutions/pg19_native_clustering/index.html", f"{b}/en/solutions/pg19_native_clustering/", f"{b}/fr/fr/solutions/pg19_native_clustering/"),
            ):
                for p in (out / en_r, out / fr_r):
                    txt = p.read_text(encoding="utf-8")
                    self.assertIn(f'href="{en_u}" hreflang="en"', txt)
                    self.assertIn(f'href="{fr_u}" hreflang="fr"', txt)
                    self.assertIn(f'href="{en_u}" hreflang="x-default"', txt)
            self.assertTrue((out / "fr/overview-fr/index.html").is_file())
            sec_m = re.search(
                r'<nav\b[^>]*class="[^"]*\bmd-nav--secondary\b[^"]*"[^>]*>(.*?)</nav>\s*(?:</li>|</div>)',
                fr_home,
                re.S,
            )
            self.assertIsNotNone(sec_m, "Missing secondary TOC nav in fr/index.html")
            toc_links = re.findall(r'<a\b[^>]*href="#[^"]+"[^>]*class="[^"]*\bmd-nav__link\b', sec_m.group(1))
            self.assertGreaterEqual(len(toc_links), 4)
            self.assertEqual(build_mkdocs.verify_mkdocs_site(out), [])

    def test_readme_website_links(self) -> None:
        for rel in ("README.md", "README.fr.md", "stacks/README.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("https://postgresql-cluster.lightpath.fr/", txt, rel)
            self.assertIn("https://multi-db-docker-env.lightpath.fr/", txt, rel)


if __name__ == "__main__":
    unittest.main()
