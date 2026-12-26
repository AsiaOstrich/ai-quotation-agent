"""Start the demo page: python -m quoting"""

import argparse
import os
from pathlib import Path

from .desk import QuoteDesk
from .erp import JsonErp
from .freight import RateTable
from .pricing import Market
from .reader import ClaudeReader, RulesReader
from .web import make_server

ROOT = Path(__file__).parent.parent

parser = argparse.ArgumentParser(prog="python -m quoting", description="AI quotation agent, sample with fictional data")
parser.add_argument("--port", type=int, default=8080)
parser.add_argument("--folder", type=Path, default=ROOT / "runs", help="where quotations are saved")
args = parser.parse_args()

reader = ClaudeReader() if os.environ.get("QUOTE_MODEL") else RulesReader()
desk = QuoteDesk(args.folder, reader, JsonErp(ROOT / "data/erp.json"), RateTable(ROOT / "data/freight.json"),
                 market=Market(ROOT / "data/competitors.json", ROOT / "data/pricing_rules.json"))
server = make_server(desk, args.port)
print(f"Reader: {reader.label}\nOpen http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
