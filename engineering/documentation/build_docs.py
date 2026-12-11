#!/usr/bin/env python3
"""Build a searchable, offline site from Git-tracked GFM. Requires Pandoc and Graphviz."""
import argparse
import concurrent.futures
import html
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
from string import Template
import subprocess
import sys
import tempfile
from urllib.parse import quote, unquote, urlsplit, urlunsplit

ASSETS = Path(__file__).resolve().parent / "docs_site"
SOURCE = "https://github.com/X-Gen-Lab/xplat"
TEXT_SOURCES = {".c", ".h", ".py", ".sh", ".ld", ".json", ".yaml", ".yml", ".toml", ".txt"}


def run(args, *, cwd=None, data=None):
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True, text=True,
                            encoding="utf-8")
    if result.returncode:
        raise ValueError(f"{args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def nodes(element):
    if isinstance(element, list):
        for child in element:
            yield from nodes(child)
    elif isinstance(element, dict):
        yield element
        yield from nodes(element.get("c", []))


def words(element):
    values = []
    for node in nodes(element):
        if node.get("t") == "Str":
            values.append(node["c"])
        elif node.get("t") in {"Code", "CodeBlock"}:
            values.append(node["c"][1])
    return " ".join(values)


def page_path(name):
    path = PurePosixPath(name)
    return str(path.with_name("index.html") if path.name.upper() == "README.MD" else path.with_suffix(".html"))


def load_page(args):
    root, name = args
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"{name}: expected a regular document in the checkout")
    ast = json.loads(run(["pandoc", "--from=gfm-raw_html", "--to=json", str(path)]))
    headings = [node["c"] for node in nodes(ast["blocks"]) if node.get("t") == "Header"]
    title = words(headings[0][2]) if headings else name
    return name, (ast, title, {heading[1][0] for heading in headings})


def diagram(source):
    # The portable diagram grammar is also valid Mermaid on GitHub.
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    if not lines or lines[0] not in {"flowchart LR", "flowchart TD", "flowchart TB"}:
        raise ValueError("offline diagram expects flowchart LR, TD or TB")
    node = r'([A-Za-z][A-Za-z0-9_]*)(?:\["([^"\]\n]+)"\])?'
    edge = re.compile(node + r"\s*-->\s*" + node)
    statements = ["digraph xplat {", "rankdir=" + ("LR" if lines[0].endswith("LR") else "TB"),
                  'node [shape=box, style=rounded];']
    for line in lines[1:]:
        match = edge.fullmatch(line)
        if not match:
            raise ValueError(f"unsupported offline diagram edge: {line}")
        left, left_label, right, right_label = match.groups()
        for identifier, label in ((left, left_label), (right, right_label)):
            if label:
                statements.append(f"{identifier} [label={json.dumps(label, ensure_ascii=False)}];")
        statements.append(f"{left} -> {right};")
    svg = run(["dot", "-Tsvg"], data="\n".join([*statements, "}"]))
    return svg[svg.index("<svg"):]


def reference_block(kind, text, repo, tracked):
    if kind == "xplat-cli-help":
        sections = []
        for line in text.splitlines():
            if not re.fullmatch(r"xplat(?: [a-z][a-z-]*)? --help", line):
                raise ValueError(f"invalid CLI help reference: {line}")
            args = line.split()[1:]
            if "xplat.py" not in tracked:
                raise ValueError("CLI reference requires the tracked checkout launcher")
            help_text = run([sys.executable, repo / "xplat.py", *args], cwd=repo)
            sections.append(f"<h3><code>{html.escape(line)}</code></h3><pre>{html.escape(help_text)}</pre>")
        return "\n".join(sections)
    sections = []
    for path in text.splitlines():
        if path not in tracked or not re.fullmatch(r"platform/schemas/[a-z0-9_-]+\.schema\.json", path):
            raise ValueError(f"expected a tracked public Schema: {path}")
        schema = json.loads((repo / path).read_text(encoding="utf-8"))
        sections.append(f"<h3>{html.escape(schema['title'])}</h3><table><tr><th>类型</th><th>必填字段</th></tr>")
        choices = [(schema.get("properties", {}).get("kind", {}).get("const", "root"), schema)]
        if "oneOf" in schema:
            choices = []
            for item in schema["oneOf"]:
                name = item["$ref"].removeprefix("#/$defs/")
                choices.append((name, schema["$defs"][name]))
        for name, value in choices:
            required = ", ".join(value.get("required", [])) or "—"
            sections.append(f"<tr><td>{html.escape(name)}</td><td><code>{html.escape(required)}</code></td></tr>")
        sections.append("</table>")
    return "\n".join(sections)


def build(repo, out):
    if out.is_symlink():
        raise ValueError("choose an output directory rather than a symbolic link")
    repo, out = repo.resolve(), out.resolve()
    tracked = set(run(["git", "ls-files", "-z"], cwd=repo).split("\0")) - {""}
    if not tracked or "README.md" not in tracked:
        raise ValueError("build from a Git checkout with a tracked README.md")
    if out == repo or repo.is_relative_to(out) or any((repo / f).is_relative_to(out) for f in tracked):
        raise ValueError("output overlaps repository sources")
    revision = run(["git", "rev-parse", "HEAD"], cwd=repo).strip()
    names = sorted(path for path in tracked if path.lower().endswith(".md")
                   and not path.startswith("engineering/records/"))
    destinations = {}
    for name in names:
        destination = page_path(name)
        if destination in destinations:
            raise ValueError(f"{name} and {destinations[destination]} both render to {destination}")
        destinations[destination] = name
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pages = dict(pool.map(load_page, ((repo, name) for name in names)))
    dirs = {str(parent) for path in tracked for parent in PurePosixPath(path).parents}
    previews = {}
    images = set()
    template = Template((ASSETS / "page.html").read_text(encoding="utf-8"))

    def rewrite(name, href, is_image):
        url = urlsplit(href)
        if url.scheme in {"http", "https", "mailto"}:
            if is_image:
                raise ValueError(f"offline images must be checked into the repository: {href}")
            return href
        if url.scheme or url.netloc:
            raise ValueError(f"unsupported link scheme: {href}")
        raw_path = unquote(url.path)
        if raw_path.startswith("/"):
            raise ValueError(f"expected a checkout-relative link: {href}")
        target = posixpath.normpath(posixpath.join(posixpath.dirname(name), raw_path)) if raw_path else name
        if target in dirs:
            readme = posixpath.normpath(posixpath.join(target, "README.md"))
            if readme in pages:
                target = readme
            else:
                return f"{SOURCE}/tree/{revision}/{quote(target)}"
        if target not in tracked or not (repo / target).is_file():
            raise ValueError(f"missing tracked file: {unquote(href)}")
        if not (repo / target).resolve().is_relative_to(repo):
            raise ValueError(f"link leaves the checkout: {unquote(href)}")
        if target in pages:
            if url.fragment and unquote(url.fragment) not in pages[target][2]:
                raise ValueError(f"missing heading: {unquote(href)}")
            destination = page_path(target)
        elif is_image:
            destination = "media/" + target
            images.add(target)
        elif PurePosixPath(target).suffix in TEXT_SOURCES and not url.fragment:
            destination = "source/" + target + ".html"
            previews[target] = destination
        else:
            return f"{SOURCE}/blob/{revision}/{quote(target)}" + (f"#{url.fragment}" if url.fragment else "")
        relative = posixpath.relpath(destination, posixpath.dirname(page_path(name)) or ".")
        return urlunsplit(("", "", quote(relative), url.query, quote(unquote(url.fragment))))

    def render(stage, path, title, body):
        page = stage / path
        page.parent.mkdir(parents=True, exist_ok=True)
        prefix = posixpath.relpath(".", posixpath.dirname(path) or ".")
        page.write_text(template.substitute(title=html.escape(title), root=prefix, content=body), encoding="utf-8")

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="xplat-docs-", dir=out.parent) as tmp:
        stage = Path(tmp)
        index = []
        for name, (ast, title, _) in pages.items():
            searchable = [words(ast["blocks"])]
            try:
                for node in nodes(ast["blocks"]):
                    kind = node.get("t")
                    if kind in {"Link", "Image"}:
                        target = node["c"][-1]
                        target[0] = rewrite(name, target[0], kind == "Image")
                    elif kind == "CodeBlock":
                        classes, source = node["c"][0][1], node["c"][1]
                        if "mermaid" in classes:
                            node.update(t="RawBlock", c=["html", diagram(source)])
                        for tag in ("xplat-cli-help", "xplat-schemas"):
                            if tag in classes:
                                reference = reference_block(tag, source, repo, tracked)
                                searchable.append(html.unescape(re.sub(r"<[^>]+>", " ", reference)))
                                node.update(t="RawBlock", c=["html", reference])
                body = run(["pandoc", "--from=json", "--to=html5", "--wrap=none"], data=json.dumps(ast))
            except ValueError as error:
                raise ValueError(f"{name}: {error}") from error
            index.append(dict(title=title, text=" ".join(searchable), url=quote(page_path(name)), path=name))
            render(stage, page_path(name), title, body)
        for target, destination in previews.items():
            text = (repo / target).read_text(encoding="utf-8")
            if target.startswith(("platform/contracts/", "platform/schemas/")):
                index.append(dict(title=target, text=text, url=quote(destination), path=target))
            source = html.escape(text)
            render(stage, destination, target, f"<h1>{html.escape(target)}</h1><pre><code>{source}</code></pre>")
        for name in images:
            target = stage / "media" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo / name, target)
        (stage / "search-index.js").write_text("window.xplatPages = " + json.dumps(index, ensure_ascii=False)
                                               + ";\n", encoding="utf-8")
        shutil.copyfile(ASSETS / "search.js", stage / "search.js")
        # Only replace files made by this generator. Protect hand-written files in the destination.
        marker = ".xplat-docs-files.json"
        generated = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
        old = set(json.loads((out / marker).read_text())) if (out / marker).is_file() else set()
        if out.exists():
            actual = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() or p.is_symlink()}
            if actual - old - {marker} or any(p.is_symlink() for p in out.rglob("*")):
                raise ValueError("output contains unrelated files, choose an empty output directory")
            for name in actual.intersection(old) - set(generated):
                (out / name).unlink()
        (stage / marker).write_text(json.dumps(generated, ensure_ascii=False), encoding="utf-8")
        shutil.copytree(stage, out, dirs_exist_ok=True)
    print(f"Built {len(pages)} documents, {len(previews)} source references: {out / 'index.html'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--out", type=Path, default=Path("build/docs"))
    options = parser.parse_args()
    try:
        build(options.repo, options.out)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
