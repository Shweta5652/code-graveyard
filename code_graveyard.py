#!/usr/bin/env python3
"""Code Graveyard: list the Python functions deleted from a Git repository."""
import argparse
import ast
import html
import subprocess
import sys
import warnings
from pathlib import Path


def git(repo, *args):
    cmd = ["git", "-C", str(repo), "-c", "core.quotePath=false", *args]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")


def parse_functions(source):
    """Return {qualified_name: (body_fingerprint, description)}, or None if unreadable."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
        found = {}

        def walk(node, prefix):
            for child in ast.iter_child_nodes(node):
                name = prefix
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = prefix + child.name + "."
                    if not isinstance(child, ast.ClassDef):
                        body = "".join(ast.dump(s) for s in child.body)
                        doc = (ast.get_docstring(child) or "").strip()
                        found[name[:-1]] = (body, doc.split("\n")[0])
                walk(child, name)

        walk(tree, "")
        return found
    except (SyntaxError, ValueError, RecursionError):
        return None


def find_deleted(repo):
    """Walk the main line of history and return (tombstones, unreadable_file_versions)."""
    log = git(repo, "log", "--reverse", "--first-parent", "--diff-merges=first-parent",
              "--raw", "--no-renames", "--no-abbrev", "--format=%x01%H%x00%an%x00%as%x00%s")
    if log.returncode:
        raise RuntimeError(log.stderr.strip())
    reader = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read_blob(sha):
        reader.stdin.write((sha + "\n").encode())
        reader.stdin.flush()
        header = reader.stdout.readline().split()
        if len(header) != 3:
            return None
        data = reader.stdout.read(int(header[2]) + 1)
        return data[:-1]

    state, dead, unreadable = {}, {}, 0
    for block in log.stdout.split("\x01")[1:]:
        lines = block.split("\n")
        sha, author, date, message = lines[0].split("\x00", 3)
        removed, added = [], {}
        for line in lines[1:]:
            if not line.startswith(":") or not line.endswith((".py", ".pyw")):
                continue
            meta, path = line.split("\t", 1)
            _, new_mode, _, new_sha, status = meta[1:].split()
            old = state.get(path, {})
            if status == "D" or not new_mode.startswith("100"):
                new = {}
            else:
                source = read_blob(new_sha)
                new = None if source is None else parse_functions(source)
                if new is None:  # keep the last readable version
                    unreadable += 1
                    continue
            entries = {}
            for name, (body, doc) in new.items():
                born = old[name]["born"] if name in old else date
                entries[name] = {"body": body, "doc": doc, "born": born}
                dead.pop((path, name), None)  # it is alive again
                if name not in old:
                    added[(path, name)] = entries[name]
            removed += [(path, n, old[n]) for n in old if n not in new]
            state[path] = entries
        for path, name, info in removed:
            # Same name elsewhere means moved. Same non-trivial body means renamed.
            match = next((e for (p, n), e in added.items()
                          if n == name or (len(info["body"]) > 120 and e["body"] == info["body"])), None)
            if match:
                match["born"] = info["born"]
                continue
            dead[(path, name)] = {"name": name, "path": path, "doc": info["doc"],
                                  "born": info["born"], "died": date, "author": author,
                                  "message": message, "commit": sha[:10]}
    reader.stdin.close()
    reader.stdout.close()
    reader.wait()
    return sorted(dead.values(), key=lambda t: t["died"], reverse=True), unreadable


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Code Graveyard</title><style>
:root{color-scheme:light dark;--bg:#e8ede9;--stone:#f8faf8;--ink:#1f2b25;--line:#8a9a90}
@media(prefers-color-scheme:dark){:root{--bg:#141c18;--stone:#222d27;--ink:#e3ebe6;--line:#56665d}}
body{font-family:Georgia,serif;background:var(--bg);color:var(--ink);margin:0;padding:24px}
input{font:inherit;width:100%;max-width:420px;padding:8px;margin-bottom:24px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:18px}
article{background:var(--stone);border:2px solid var(--line);border-bottom-width:8px;
border-radius:90px 90px 6px 6px;padding:36px 18px 16px;text-align:center;overflow-wrap:anywhere}
h2{font-size:1.1rem}small{display:block;line-height:1.6}</style></head><body>
<h1>Code Graveyard</h1><p>__SUMMARY__</p>
<input id="q" placeholder="Search by name, file or person" aria-label="Search"><main>__CARDS__</main>
<script>document.getElementById("q").oninput=e=>{const q=e.target.value.toLowerCase();
for(const c of document.querySelectorAll("article"))c.hidden=!c.textContent.toLowerCase().includes(q)}</script>
</body></html>"""


def render(tombstones, repo_name):
    cards = []
    for t in tombstones:
        e = {k: html.escape(v) for k, v in t.items()}
        cards.append(
            f"<article><h2>{e['name']}()</h2><p>{e['doc'] or 'No description found'}</p>"
            f"<small>{e['path']}<br>Born: {e['born']}<br>Died: {e['died']}<br>"
            f"Removed by: {e['author']}<br>“{e['message']}”<br>Commit {e['commit']}</small></article>")
    summary = f"{len(tombstones)} deleted functions found in {html.escape(repo_name)}."
    head, tail = PAGE.replace("__SUMMARY__", summary).split("__CARDS__")
    return head + "".join(cards) + tail


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", nargs="?", default=".", help="path to a local Git repository")
    parser.add_argument("-o", "--output", default="graveyard.html", help="report file to create")
    args = parser.parse_args(argv)
    try:
        repo = Path(args.repo).resolve()
        if not repo.is_dir():
            raise RuntimeError(f"Folder not found: {repo}")
        if git(repo, "rev-parse", "--git-dir").returncode:
            raise RuntimeError(f"Not a Git repository: {repo}")
        if git(repo, "rev-parse", "--verify", "HEAD").returncode:
            raise RuntimeError("This repository has no commits yet.")
        if git(repo, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
            print("Warning: shallow clone, so older history is missing.", file=sys.stderr)
        tombstones, unreadable = find_deleted(repo)
        Path(args.output).write_text(render(tombstones, repo.name), encoding="utf-8", errors="replace")
    except FileNotFoundError as error:
        missing = "Git is not installed or not on PATH." if error.filename == "git" else str(error)
        print(f"Error: {missing}", file=sys.stderr)
        return 1
    except (RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Found {len(tombstones)} deleted functions. Report: {Path(args.output).resolve()}")
    if unreadable:
        print(f"Note: {unreadable} file versions could not be read by this Python version.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
