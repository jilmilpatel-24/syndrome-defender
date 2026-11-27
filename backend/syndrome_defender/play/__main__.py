"""Start the Python version of the game:

    cd backend
    source .venv/bin/activate
    python -m syndrome_defender.play            # opens http://localhost:8080 in your browser
    python -m syndrome_defender.play --no-browser --port 8090
"""

import argparse

from nicegui import ui

from . import app  # noqa: F401  (registers the pages)

parser = argparse.ArgumentParser(description="Syndrome Defender (Python / NiceGUI)")
parser.add_argument("--port", type=int, default=8080)
parser.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 = only this computer; 0.0.0.0 = also others on your Wi-Fi")
parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab automatically")
args = parser.parse_args()

ui.run(title="Syndrome Defender", host=args.host, port=args.port, show=not args.no_browser, reload=False,
       dark=True, favicon="🛡️")
