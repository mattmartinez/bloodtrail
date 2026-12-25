"""Bundle the offline viewer for native and WebAssembly builds."""

import argparse
import base64
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
OUTPUT = ROOT / "viewer_assets.blood"


def read(name):
    return (DOCS / name).read_text(encoding="utf-8")


def data_uri(name, mime):
    encoded = base64.b64encode((DOCS / name).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def replace_once(text, tag, replacement):
    if text.count(tag) != 1:
        raise ValueError(f"Expected exactly one {tag} in viewer assets")
    return text.replace(tag, replacement)


def stylesheet():
    css = read("trail.css")
    for name in ("fonts/anton.woff2", "fonts/openmono-kinky-400.woff2"):
        css = replace_once(css, name, data_uri(name, "font/woff2"))
    licenses = read("fonts/Anton-OFL.txt") + "\n" + read("fonts/OpenMono-OFL.txt")
    return f"<style>\n/*\n{licenses}\n*/\n{css}</style>"


def bundle():
    html = read("trail.html").replace("bloodtrail.svg", data_uri("bloodtrail.svg", "image/svg+xml"))
    for directive in ("style-src", "font-src", "img-src"):
        html = replace_once(html, f"{directive} 'self'", directive)
    html = replace_once(html, '<link rel="stylesheet" href="trail.css" />', stylesheet())
    hashes = []
    for name in ("flow.js", "trail.js"):
        js = read(name)
        digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode("ascii")
        hashes.append(f"'sha256-{digest}'")
        html = replace_once(html, f'<script src="{name}"></script>', f"<script>{js}</script>")
    html = replace_once(html, "script-src 'self'", "script-src " + " ".join(hashes))
    slot = '<script src="sample.js"></script>'
    if html.count(slot) != 1 or '"###' in html:
        raise ValueError("Check the sample script and Blood raw string delimiters")
    before, after = html.split(slot)
    return (
        "namespace bloodtrail\n\n"
        f'pub const HTML_PREFIX: str = r###"{before}<script id="receipts" type="application/json">"###\n\n'
        f'pub const HTML_SUFFIX: str = r###"</script>{after}"###\n'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    code = bundle().encode("utf-8")
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_bytes() != code:
            raise SystemExit("Viewer assets are stale. Run python3 tools/embed_viewer.py")
    else:
        OUTPUT.write_bytes(code)


if __name__ == "__main__":
    main()
