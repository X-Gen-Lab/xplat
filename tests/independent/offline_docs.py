"""Walk the generated local site and compare its displayed CLI help to an installed wheel."""
import argparse
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Thread
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []
        self.anchors = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.anchors.add(attributes["id"])
        key = "href" if tag in {"a", "link"} else "src" if tag in {"script", "img"} else None
        if key and attributes.get(key):
            self.targets.append(attributes[key])


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def internal_links(site):
    parsed = {}
    total = 0
    for path in site.rglob("*.html"):
        links = Links()
        links.feed(path.read_text(encoding="utf-8"))
        parsed[path] = links
    for source, page in parsed.items():
        for target in page.targets:
            url = urlsplit(target)
            if url.scheme or url.netloc:
                continue
            path = (source.parent / unquote(url.path)).resolve() if url.path else source
            require(path.is_relative_to(site) and path.is_file(), f"{source}: missing {target}")
            if url.fragment and path in parsed:
                require(unquote(url.fragment) in parsed[path].anchors, f"{source}: invalid fragment {target}")
            total += 1
    return {"html_pages": len(parsed), "local_hrefs_and_assets": total}


def check(site, cli, browser):
    result = internal_links(site)
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "XPLAT_ROOT"}}
    env["PYTHONNOUSERSITE"] = "1"
    class LocalFiles(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = partial(LocalFiles, directory=site)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as runtime:
        origin = f"http://127.0.0.1:{server.server_port}"
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        chromium = runtime.chromium.launch(executable_path=browser, headless=True)
        context = chromium.new_context()
        page = context.new_page()
        outbound = []
        def local_only(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                outbound.append(route.request.url)
                route.abort()

        context.route("**/*", local_only)
        page.goto(origin + "/index.html")
        docs = page.locator("main a[href='docs/index.html']")
        require(docs.count() > 0, "documentation hub is missing from the public homepage")
        docs.first.click()
        require(page.locator("main a[href='guides/developer.html']").count() > 0, "developer guide unreachable")
        page.locator("main a[href='guides/developer.html']").first.click()
        require(page.locator("main h1").count() > 0, "developer guide did not render")
        search = page.locator("#query")
        search.fill("仓外 组件")
        matches = page.locator("#results a")
        require(0 < matches.count() <= 20, "search returned no possible entry or exceeded display limit")
        href = matches.first.get_attribute("href")
        matches.first.click()
        require(page.url.startswith(origin + "/") and page.locator("main h1").count() > 0, "search result did not open offline")
        page.locator("#query").fill("zzzz-no-field-meter-match-62348")
        require(page.locator("#results a").count() == 0 and page.locator("#results").inner_text().strip(),
                "empty-result feedback missing")
        page.locator("#query").fill("")
        require(page.locator("#results li").count() == 0, "clear search kept a stale entry")
        page.goto(origin + "/docs/specifications/cli.html")
        samples = page.locator("main h3").all()
        verified = []
        for heading in samples:
            words = heading.inner_text().split()
            if not words or words[0] != "xplat":
                continue
            require(words[-1] == "--help", f"unexpected help title {words}")
            expected = subprocess.check_output([cli, *words[1:]], cwd=site, env=env, text=True).strip()
            displayed = heading.locator("xpath=following-sibling::pre[1]").inner_text().strip()
            require(expected == displayed, f"published page differs from installed {' '.join(words)}")
            verified.append(" ".join(words))
        require({"xplat --help", "xplat configure --help", "xplat build --help", "xplat verify --help"} <= set(verified),
                "installation through verification CLI examples are missing")
        require(not outbound, f"offline site attempted network requests {outbound}")
        result.update(search_destination=href, help_commands=verified, outbound_requests=len(outbound))
        context.close()
        chromium.close()
        server.shutdown()
        worker.join()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--chromium", default=shutil.which("chromium"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = json.dumps(check(args.site.resolve(), args.cli.resolve(), args.chromium), indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(data)
    print(data, end="")
