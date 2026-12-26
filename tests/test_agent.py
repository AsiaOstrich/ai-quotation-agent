import json
import threading
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from openpyxl import load_workbook

from evals.run import RECORDED, grade, load_cases, outcome, prompt_id
from quoting.desk import DeskError, QuoteDesk
from quoting.engine import prepare
from quoting.erp import JsonErp
from quoting.freight import RateTable
from quoting.numbers import date_in, days_in, numbers_in
from quoting.reader import ClaudeReader, QuoteRequest, ReaderError, RecordedReader, RulesReader, SetupError
from quoting.web import make_server

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 12, 26)
CASES = {c["id"]: c for c in load_cases()["cases"]}
ERP = JsonErp(ROOT / "data/erp.json")
RATES = RateTable(ROOT / "data/freight.json")
RECORDED_READER = RecordedReader(RECORDED, {i: c["message"] for i, c in CASES.items()})
MAIN = CASES["sea_basic"]["message"]


def desk(tmp_path, reader=RECORDED_READER):
    return QuoteDesk(tmp_path, reader, ERP, RATES, lambda: TODAY)


def codes(record):
    return [q["code"] for q in record["questions"]]


# --- evaluation cases ---------------------------------------------------------

@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_saved_ai_answers_give_the_expected_result(case):
    assert grade(case["expect"], outcome(RECORDED_READER, case["message"], TODAY)) == "pass"


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_stand_in_may_ask_too_much_but_never_makes_a_wrong_quote(case):
    assert grade(case["expect"], outcome(RulesReader(), case["message"], TODAY)) != "WRONG QUOTE"


@pytest.mark.parametrize("path", sorted((RECORDED.parent / "claude_code").glob("*.json")), ids=lambda p: p.stem)
def test_messages_read_separately_never_make_a_wrong_quote(path):
    reader = RecordedReader(path, {i: c["message"] for i, c in CASES.items()})
    grades = {i: grade(c["expect"], outcome(reader, c["message"], TODAY)) for i, c in CASES.items()}
    assert "WRONG QUOTE" not in grades.values()


def test_saved_answers_belong_to_the_current_prompt():
    assert json.loads(RECORDED.read_text(encoding="utf-8"))["prompt_id"] == prompt_id()


# --- numbers ------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("1,200 個", {"1200"}), ("三塊九", {"3.9"}), ("兩塊三", {"2.3"}), ("六塊半", {"6.5"}), ("4 塊 2", {"4.2"}),
    ("3塊25", {"3.25"}), ("十二塊", {"12"}), ("一個四塊", {"4"}), ("五百一十組", {"510"}), ("兩千五", {"2500"}),
    ("兩千零五", {"2005"}), ("一萬二", {"12000"}), ("5千", {"5000"}), ("三點九", {"3.9"}), ("10打", {"120"}),
    ("USD 4.95", {"4.95"}), ("a few", set()),
])
def test_numbers(text, expected):
    assert numbers_in(text) == {Decimal(x) for x in expected}


def test_days():
    assert days_in("兩個禮拜") == {14} and days_in("30 天") == {30} and days_in("2 weeks") == {14} and days_in("一個月") == {30}
    assert days_in("two weeks") == {14}


@pytest.mark.parametrize("text, expected", [
    ("寫到明年1/31", date(2027, 1, 31)), ("2027/1/31", date(2027, 1, 31)), ("2027年2月5日", date(2027, 2, 5)),
    ("till end of January", None), ("1/2", None), ("2027/2/30", None), ("30 天", None),
])
def test_dates(text, expected):
    assert date_in(text, TODAY) == expected


# --- the AI is checked, not trusted -------------------------------------------

def request_for_main(**item):
    request = RECORDED_READER.read(MAIN).model_dump()
    request["items"][0] |= item
    return QuoteRequest.model_validate(request)


@pytest.mark.parametrize("wrong, code", [
    ({"unit_price": 3.6}, "PRICE_NEEDED"),
    ({"quantity": 12000}, "QTY_NEEDED"),
    ({"unit_price": 4.5, "price_words": "4.5 美金"}, "PRICE_NEEDED"),  # words that are not in the message
    ({"product_words": "白色保溫杯"}, "PRODUCT_UNCLEAR"),
])
def test_a_wrong_ai_reading_becomes_a_question(wrong, code):
    result = prepare(request_for_main(**wrong), MAIN, {}, ERP, RATES, TODAY)
    assert result.draft is None and [q.code for q in result.questions] == [code]


# --- ERP search ---------------------------------------------------------------

@pytest.mark.parametrize("words, found, certain", [
    ("白的500cc保溫杯", ["TB-500-WHT"], True), ("750藍", ["TB-750-BLU"], True), ("七百五 藍色那支", ["TB-750-BLU"], True),
    ("blue 500 ml tumblers", ["TB-500-BLU"], True), ("tb-750-blu", ["TB-750-BLU"], True),
    ("500ml 保溫杯（海洋藍）", ["TB-500-BLU"], True), ("travel cutlery sets", ["CT-SET3"], True),
    ("藍色保溫杯", ["TB-500-BLU", "TB-750-BLU"], False), ("紅色便當盒", ["LB-900-GRN"], False),
    ("綠色", ["LB-900-GRN"], False), ("白色750ml保溫杯", [], False), ("雨傘", [], False), ("", [], False),
])
def test_product_search(words, found, certain):
    match = ERP.find_products(words)
    assert [r["code"] for r in match.records] == found and match.certain is certain


def test_customer_search():
    assert ERP.find_customers("溫哥華那家").certain
    assert not ERP.find_customers("溫哥華新客戶").certain
    assert not ERP.find_customers("楓嶺").certain


# --- questions and answers ----------------------------------------------------

def test_answers_complete_the_quote(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_two_customers"]["message"])
    assert [o["value"] for o in r["questions"][0]["options"]] == ["C002", "C003"]
    r = d.answer(r["number"], {"customer": "C003"})
    # 40 cartons x 9.6 kg = 384 kg: too heavy for courier, and the Toronto sea rate is old
    assert codes(r) == ["FREIGHT_NO_RATE"] and r["questions"][0]["kind"] == "blocked"


def test_freight_options_show_the_real_cost(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_no_freight"]["message"])
    assert [(o["value"], o["en"]) for o in r["questions"][0]["options"]] == [
        ("courier", "Air courier (DHL) USD 1344.02"), ("sea", "Sea freight (LCL) USD 155.00")]
    assert d.answer(r["number"], {"freight_mode": "sea"})["draft"]["total"] == "2675.00"


def test_a_yes_counts_only_for_the_price_that_was_shown(tmp_path):
    message = CASES["ask_below_floor"]["message"]
    request = RECORDED_READER.read(message)
    assert prepare(request, message, {"item1.floor": "yes:4.0"}, ERP, RATES, TODAY).draft
    again = prepare(request, message, {"item1.floor": "yes:4.0", "item1.price": "3.50"}, ERP, RATES, TODAY)
    assert again.draft is None and [q.code for q in again.questions] == ["PRICE_BELOW_FLOOR"]


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "NaN", "Infinity", "1.5"])
def test_a_bad_quantity_answer_asks_again(tmp_path, bad):
    d = desk(tmp_path)
    r = d.start(CASES["ask_quantity_range"]["message"])
    assert codes(d.answer(r["number"], {"item1.quantity": bad})) == ["QTY_NEEDED"]


def test_a_very_long_validity_asks_again():
    message = "漢堡要白色保溫杯 600 個，一個 4.2 美金，海運，有效 99999999 天"
    request = RECORDED_READER.read(CASES["ask_no_freight"]["message"]).model_copy(
        update={"freight_mode": "sea", "valid_days": 99999999, "valid_words": "99999999 天"})
    for answers in ({}, {"valid_days": "99999999"}):
        assert [q.code for q in prepare(request, message, answers, ERP, RATES, TODAY).questions] == ["VALID_NEEDED"]


def test_a_customer_on_hold_cannot_be_answered_away(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_customer_on_hold"]["message"])
    assert codes(d.answer(r["number"], {"customer.status": "yes"})) == ["CUSTOMER_HOLD"]


# --- approval -----------------------------------------------------------------

def test_only_a_person_can_make_the_final_file(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    n = r["number"]
    assert r["status"] == "draft" and r["files"] == ["check-sheet.xlsx", "quotation-DRAFT.pdf"]
    with pytest.raises(DeskError, match="name"):
        d.approve(n, "  ", r["fingerprint"])
    with pytest.raises(DeskError, match="changed"):
        d.approve(n, "Test Person", "something else")
    r = d.approve(n, "Test Person", r["fingerprint"])
    assert r["files"] == ["check-sheet.xlsx", "quotation.pdf"] and r["approved_by"] == "Test Person"
    with pytest.raises(DeskError, match="cannot change"):
        d.answer(n, {"customer": "C002"})


def test_a_quote_with_open_questions_cannot_be_approved(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_no_price"]["message"])
    assert r["files"] == []
    with pytest.raises(DeskError):
        d.approve(r["number"], "Test Person", "")


def test_check_sheet_shows_where_each_figure_came_from(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    rows = list(load_workbook(d.file(r["number"], "check-sheet.xlsx"))["1 Sources"].values)
    assert ("item1.price", "3.90", "message: 三塊九美金") in [x[:3] for x in rows]


def test_message_words_never_become_a_spreadsheet_formula(tmp_path):
    message = '=HYPERLINK("http://x.example") ' + MAIN

    class Fixed:
        label, is_ai = "test", False

        def read(self, _):
            return RECORDED_READER.read(MAIN)

    d = desk(tmp_path, Fixed())
    r = d.start(message)
    cell = load_workbook(d.file(r["number"], "check-sheet.xlsx"))["1 Sources"]["B3"]
    assert cell.value == message and cell.data_type == "s"


def test_file_names_cannot_leave_the_folder(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    for number, name in [("..", "quotation.pdf"), (r["number"], "../record.json"), (r["number"], "record.json")]:
        with pytest.raises(DeskError):
            d.file(number, name)


# --- web page -----------------------------------------------------------------

def test_web_flow(tmp_path):
    server = make_server(desk(tmp_path), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def post(path, body, kind="application/json"):
        return json.load(urlopen(Request(base + path, json.dumps(body).encode(), {"Content-Type": kind})))

    try:
        r = post("/api/start", {"message": MAIN})
        r = post("/api/approve", {"number": r["number"], "name": "Test Person", "fingerprint": r["fingerprint"]})
        assert urlopen(f"{base}/files/{r['number']}/quotation.pdf").read(5) == b"%PDF-"
        for path, body, kind, status in [("/api/start", {"message": MAIN}, "text/plain", 415),
                                         ("/api/start", {}, "application/json", 400),
                                         ("/api/start", {"message": " "}, "application/json", 400)]:
            with pytest.raises(HTTPError) as e:
                post(path, body, kind)
            assert e.value.code == status
    finally:
        server.shutdown()


# --- Claude API code, against a fake local server (no real model, no key) -----

@pytest.fixture
def fake_api():
    pytest.importorskip("anthropic")
    seen, reply = [], {}

    class Api(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"id": "msg_1", "type": "message", "role": "assistant", "model": "test-model",
                               "content": [{"type": "text", "text": reply["text"]}], "stop_reason": reply["stop"],
                               "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
            self.send_response(reply.get("status", 200))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen, reply
    server.shutdown()


def test_claude_reader_sends_the_message_and_reads_the_answer(fake_api):
    import anthropic

    url, seen, reply = fake_api
    expected = RECORDED_READER.read(MAIN)
    reply |= {"text": expected.model_dump_json(), "stop": "end_turn"}
    reader = ClaudeReader("test-model", anthropic.Anthropic(api_key="test", base_url=url))
    assert reader.read(MAIN) == expected
    sent = seen[0]
    assert sent["messages"] == [{"role": "user", "content": MAIN}]
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "Nordhafen" not in json.dumps(sent)  # ERP data is not sent to the AI

    for text, stop in [("{", "max_tokens"), ("", "refusal"), (expected.model_dump_json(), "max_tokens")]:
        reply |= {"text": text, "stop": stop}
        with pytest.raises(ReaderError):
            reader.read(MAIN)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_wrong_key_or_model_stops_at_once(fake_api, status):
    import anthropic

    url, _, reply = fake_api
    reply |= {"text": "", "stop": "end_turn", "status": status}
    with pytest.raises(SetupError):
        ClaudeReader("test-model", anthropic.Anthropic(api_key="test", base_url=url)).read(MAIN)


def test_claude_reader_needs_a_model_id(monkeypatch):
    monkeypatch.delenv("QUOTE_MODEL", raising=False)
    with pytest.raises(ReaderError, match="QUOTE_MODEL"):
        ClaudeReader()
