# wp-link-check

One-file link checker for WordPress sites. It reads the site's `wp-sitemap.xml`, crawls internal
pages, checks every internal and external link once, and writes a JSON report of broken links with
the pages that use them.

It runs weekly on [minutemindai.com](https://minutemindai.com), a free AI-tools guide site, to catch
dead sources and broken internal links before readers do.

## Why another link checker

- **No setup:** one Python file, two dependencies, works on any WordPress site with core sitemaps.
- **Fewer false alarms:** sites that block bots (social networks, some government and finance sites)
  are reported as "open by hand", not as broken.
- **Useful report:** each broken link lists the pages that link to it, so you know what to edit.
- **Skips noise:** share buttons, `wp-admin`, feeds and API paths are ignored.

## Use

```sh
pip install -r requirements.txt
python3 linkcheck.py https://example.com
python3 linkcheck.py https://example.com --max-pages 50 --out report/link-check.json
```

For a Markdown table you can paste into an issue, run:

```sh
python3 linkcheck.py https://example.com --format md
```

This writes `link-check.md` (or the path passed to `--out`). Each broken link
gets one row with its status and all referring pages. Use the default JSON
report for unverified links and internal redirects. Both formats print the
same short JSON summary to stdout.

JSON report (short):

```json
{
  "site": "https://example.com",
  "pages_crawled": 48,
  "links_checked": 912,
  "broken_count": 3,
  "broken": [{"url": "https://old-tool.example/pricing", "status": 404, "pages": ["https://example.com/best-ai-tools/"]}],
  "unverified": [],
  "internal_redirects": []
}
```

## Run it every week on GitHub

`.github/workflows/link-check.yml` runs every Monday. Set a repository variable `SITE_URL`
(Settings, Secrets and variables, Actions, Variables) and download the report from the run's artifacts.

## Contributing

Issues and pull requests are welcome, especially for other sitemap formats (Yoast, Rank Math)
and a Markdown report. Look for `good first issue`.

## License

MIT, see [LICENSE](LICENSE).
