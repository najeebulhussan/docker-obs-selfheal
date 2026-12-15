"""Build a self-contained operator walkthrough with synthetic data and no network."""

from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
web = root / "selfheal/web"
html = (web / "index.html").read_text(encoding="utf-8")
script = (root / "examples/training.js").read_text(encoding="utf-8")
app = (web / "app.js").read_text(encoding="utf-8")
# The walkthrough never needs a network client or an operator key.
app = app[:app.index("async function api(")] + app[app.index("function lock("):]
html = html.replace('<link rel="stylesheet" href="app.css">',
                    "<style>" + (web / "app.css").read_text(encoding="utf-8") + "</style>")
html = html.replace('<script defer src="app.js"></script>', '')
html = html.replace('</body>', f'<script>{script}\n{app}</script></body>')
html = html.replace('<head>', """<head>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; form-action 'none'">""")
Path(sys.argv[1]).write_text(html, encoding="utf-8")
