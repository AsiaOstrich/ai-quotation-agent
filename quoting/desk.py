"""One folder for each quotation, from the message to the approved file.

There is no send function. After approval, a person sends the PDF.
"""

import hashlib
import json
import re
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .documents import write_check_sheet, write_pdf
from .engine import prepare
from .erp import ErpClient
from .freight import RateTable
from .pricing import Market, advise
from .reader import QuoteRequest, Reader


class DeskError(Exception):
    """The step is not allowed. The message is safe to show. `record` is set when the quotation changed."""

    def __init__(self, message: str, record: dict | None = None):
        super().__init__(message)
        self.record = record


def _is_price(text) -> bool:
    try:
        value = Decimal(str(text).replace(",", "").strip())
    except InvalidOperation:
        return False
    return value.is_finite() and value > 0


class QuoteDesk:
    def __init__(self, folder: Path, reader: Reader, erp: ErpClient, rates: RateTable,
                 today: Callable[[], date] = date.today, market: Market | None = None):
        self.folder, self.reader, self.erp, self.rates, self.today = folder, reader, erp, rates, today
        self.market = market  # None: no price advice
        self._lock = threading.Lock()
        folder.mkdir(parents=True, exist_ok=True)

    def start(self, message: str) -> dict:
        message = message.strip()
        if not message:
            raise DeskError("Write a message first.")
        request = self.reader.read(message)
        with self._lock:
            today = self.today()
            used = [int(p.name[-3:]) for p in self.folder.glob(f"Q-{today:%Y%m%d}-???")]
            number = f"Q-{today:%Y%m%d}-{max(used, default=0) + 1:03d}"
            (self.folder / number).mkdir()
            record = {"number": number, "message": message, "reader": self.reader.label, "reader_is_ai": self.reader.is_ai,
                      "request": request.model_dump(), "answers": {}, "approved_by": None, "approved_at": None}
            return self._update(record)

    def answer(self, number: str, answers: dict[str, str]) -> dict:
        with self._lock:
            record = self.load(number)
            if record["status"] == "approved":
                raise DeskError("This quotation is approved and cannot change. Start a new one.")
            known = {q["id"] for q in record["questions"]}
            if record["status"] == "draft":  # a person may still choose another price
                known = {f"item{n}.price" for n, _ in enumerate(record["draft"]["lines"], 1)}
                if not all(map(_is_price, answers.values())):
                    raise DeskError("Type a price above zero.")
            if not answers or not set(answers) <= known:
                raise DeskError("That is not one of the open questions.")
            record["answers"] |= {k: str(v) for k, v in answers.items()}
            return self._update(record)

    def approve(self, number: str, name: str, fingerprint: str) -> dict:
        """The approver signs exactly the draft they saw: the fingerprint must match."""
        with self._lock:
            record = self.load(number)
            if record["status"] != "draft":
                raise DeskError("Only a finished draft can be approved.")
            if record["draft"]["date"] != self.today().isoformat():
                raise DeskError("This draft is from another day, so it was worked out again with today's date and rates. "
                                "Read it again.", self._update(record))
            if not name.strip():
                raise DeskError("Type your name to approve.")
            if fingerprint != record["fingerprint"] or fingerprint != self._fingerprint(record["draft"]):
                raise DeskError("The draft changed after you opened it. Read it again.")
            record |= {"status": "approved", "approved_by": name.strip(),
                       "approved_at": datetime.now().astimezone().isoformat(timespec="seconds")}
            folder = self.folder / number
            write_pdf(record["draft"], number, folder / "quotation.pdf", approved=True)
            write_check_sheet(record, folder / "check-sheet.xlsx")
            (folder / "quotation-DRAFT.pdf").unlink(missing_ok=True)
            return self._save(record)

    def load(self, number: str) -> dict:
        path = self.folder / number / "record.json"
        if not re.fullmatch(r"Q-\d{8}-\d{3}", number) or not path.is_file():
            raise DeskError("There is no such quotation.")
        return json.loads(path.read_text(encoding="utf-8"))

    def file(self, number: str, name: str) -> Path:
        self.load(number)
        path = self.folder / number / name
        if name not in ("quotation.pdf", "quotation-DRAFT.pdf", "check-sheet.xlsx") or not path.is_file():
            raise DeskError("There is no such file.")
        return path

    def _update(self, record: dict) -> dict:
        result = prepare(QuoteRequest.model_validate(record["request"]), record["message"], record["answers"],
                         self.erp, self.rates, self.today())
        record |= {"status": "draft" if result.draft else "questions", "questions": [asdict(q) for q in result.questions],
                   "draft": result.draft, "fingerprint": self._fingerprint(result.draft) if result.draft else None}
        record["advice"] = self._advice(result.items)
        if result.draft:
            folder = self.folder / record["number"]
            write_pdf(result.draft, record["number"], folder / "quotation-DRAFT.pdf", approved=False)
            write_check_sheet(record, folder / "check-sheet.xlsx")
        return self._save(record)

    def _advice(self, items: list[dict]) -> list[dict]:
        """Kept beside the draft, not inside it, so it cannot reach the customer's PDF."""
        if not self.market:
            return []
        return [advise(i, i["customer"]["currency"], self.erp.last_price(i["customer"]["code"], i["product"]["code"]),
                       self.market, self.today()) for i in items]

    def _save(self, record: dict) -> dict:
        folder = self.folder / record["number"]
        record["files"] = sorted(p.name for p in folder.iterdir() if p.suffix in (".pdf", ".xlsx"))
        (folder / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return record

    @staticmethod
    def _fingerprint(draft: dict) -> str:
        return hashlib.sha256(json.dumps(draft, sort_keys=True).encode()).hexdigest()
