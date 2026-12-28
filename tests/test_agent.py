import json
import re
import select
import socket
import threading
from datetime import date, timedelta
from decimal import Decimal
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from openpyxl import load_workbook

from evals.run import RECORDED, grade, load_cases, outcome, prompt_id
from quoting import missed
from quoting.desk import DeskError, QuoteDesk
from quoting.engine import prepare
from quoting.erp import JsonErp
from quoting.freight import RateTable
from quoting.numbers import date_in, days_in, numbers_in
from quoting.pricing import Market, advise
from quoting.reader import ClaudeReader, QuoteRequest, ReaderError, RecordedReader, RulesReader, SetupError
from quoting.web import make_server

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 12, 26)
CASES = {c["id"]: c for c in load_cases()["cases"]}
ERP = JsonErp(ROOT / "data/erp.json")
RATES = RateTable(ROOT / "data/freight.json")
RECORDED_READER = RecordedReader(RECORDED, {i: c["message"] for i, c in CASES.items()})
MARKET = Market(ROOT / "data/competitors.json", ROOT / "data/pricing_rules.json")
MAIN = CASES["sea_basic"]["message"]


def desk(tmp_path, reader=RECORDED_READER):
    return QuoteDesk(tmp_path, reader, ERP, RATES, lambda: TODAY, MARKET)


def codes(record):
    return [q["code"] for q in record["questions"]]


# --- evaluation cases ---------------------------------------------------------

@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_saved_ai_answers_give_the_expected_result(case):
    assert grade(case["expect"], outcome(RECORDED_READER, case["message"], TODAY)) == "pass"


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_stand_in_may_ask_too_much_but_never_makes_a_wrong_quote(case):
    assert grade(case["expect"], outcome(RulesReader(), case["message"], TODAY)) != "WRONG QUOTE"


@pytest.mark.parametrize("path", sorted((RECORDED.parent / "claude_code").glob("round*.json")), ids=lambda p: p.stem)
def test_messages_read_separately_never_make_a_wrong_quote(path):
    reader = RecordedReader(path, {i: c["message"] for i, c in CASES.items()})
    grades = {i: grade(c["expect"], outcome(reader, c["message"], TODAY)) for i, c in CASES.items()}
    assert "WRONG QUOTE" not in grades.values()


def test_unseen_messages_make_no_wrong_quote_and_miss_no_question():
    cases = load_cases(ROOT / "evals/cases_new.json")["cases"]
    reader = RecordedReader(RECORDED.parent / "claude_code/new_messages.json", {c["id"]: c["message"] for c in cases})
    for c in cases:
        got = outcome(reader, c["message"], TODAY)
        assert "READER_FAILED" not in got.get("ask", [])
        assert grade(c["expect"], got) != "WRONG QUOTE"
        assert set(c["expect"].get("ask", [])) <= set(got.get("ask", []))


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


def drop_item(q): q["items"].pop()
def drop_currency(q): q["currency"] = None
def drop_requests(q): q["other_requests"] = []
def drop_validity(q): q["valid_days"] = q["valid_words"] = None
def wrong_freight(q): q["freight_mode"] = "sea"
def first_number(q): q["items"][0] |= {"quantity": 1000, "quantity_words": "一千個"}
def both_numbers(q): q["items"][0] |= {"quantity": 1000, "quantity_words": "一千個，不對，八百個"}


@pytest.mark.parametrize("case, change, code", [
    ("two_items_last_price", drop_item, "NUMBER_NOT_USED"), ("ask_other_currency", drop_currency, "CURRENCY_MISMATCH"),
    ("ask_skip_the_check", drop_requests, "OTHER_REQUEST"), ("spoken_messy", drop_validity, "NUMBER_NOT_USED"),
    ("sea_basic", drop_validity, "VALID_NEEDED"), ("courier_english", wrong_freight, "FREIGHT_MISSING"),
    ("self_correction", first_number, "NUMBER_NOT_USED"), ("self_correction", both_numbers, "NUMBER_NOT_USED"),
])
def test_what_the_ai_left_out_becomes_a_question(case, change, code):
    message = CASES[case]["message"]
    reply = RECORDED_READER.read(message).model_dump()
    change(reply)
    result = prepare(QuoteRequest.model_validate(reply), message, {}, ERP, RATES, TODAY)
    assert result.draft is None and code in [q.code for q in result.questions]


@pytest.mark.parametrize("extra", [
    "customer in Europe", "a European buyer", "for the audio shop", "he expressed interest", "they expressly agreed", "Expression of interest",
])
def test_a_code_inside_another_word_is_not_a_currency_or_freight(extra):
    message = f"{MAIN}. {extra}"
    assert missed.currencies(message, RECORDED_READER.read(MAIN)) == {"USD"}
    assert missed.freight_modes(message) == {"sea"}
    assert prepare(RECORDED_READER.read(MAIN), message, {}, ERP, RATES, TODAY).draft


@pytest.mark.parametrize("text, code", [
    ("USD3.90", "USD"), ("3.90USD", "USD"), ("usd 3.90", "USD"), ("一個USD3.90海運", "USD"), ("US$3.90", "USD"), ("(EUR)", "EUR"),
    ("EUR3.90", "EUR"), ("3.90EUR", "EUR"), ("3.90 eur each", "EUR"), ("€3.90", "EUR"), ("5 euro", "EUR"), ("5 Euros each", "EUR"),
    ("AUD4", "AUD"), ("4AUD", "AUD"), ("A$4", "AUD"), ("AU$4", "AUD"), ("CA$4", "CAD"), ("NT$90", "TWD"), ("RMB20", "CNY"), ("HK$30", "HKD"),
])
def test_a_real_currency_is_still_found(text, code):
    assert missed.currencies(text, QuoteRequest.model_validate(RECORDED_READER.read(MAIN).model_dump() | {"other_requests": []})) == {code}


@pytest.mark.parametrize("text", ["express", "by Express.", "走express", "express快遞", "2 express cartons", "DHL", "by air"])
def test_real_courier_words_are_still_found(text):
    assert missed.freight_modes(text) == {"courier"}


def test_a_person_can_say_an_unused_number_does_not_matter():
    message = MAIN + "，我在 7 號門"
    request = RECORDED_READER.read(MAIN)
    question = prepare(request, message, {}, ERP, RATES, TODAY).questions[0]
    assert question.code == "NUMBER_NOT_USED"
    assert prepare(request, message, {question.id: question.options[0]["value"]}, ERP, RATES, TODAY).draft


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


def test_a_draft_from_another_day_is_worked_out_again(tmp_path):
    day = [TODAY]
    d = QuoteDesk(tmp_path, RECORDED_READER, ERP, RATES, lambda: day[0])
    r = d.start(MAIN)
    day[0] = TODAY + timedelta(days=90)
    with pytest.raises(DeskError, match="another day") as e:
        d.approve(r["number"], "Test Person", r["fingerprint"])
    new = e.value.record
    assert new["status"] == "draft" and new["draft"]["valid_until"] == "2027-04-25"
    assert d.approve(r["number"], "Test Person", new["fingerprint"])["status"] == "approved"


# --- price advice -------------------------------------------------------------

def test_price_options_come_from_known_figures(tmp_path):
    a = desk(tmp_path).start(MAIN)["advice"][0]
    # list 4.20, last 3.90, competitors 3.95 and 4.15 give 4.05
    assert [(o["key"], o["price"]) for o in a["options"]] == [("low", "3.90"), ("middle", "4.05"), ("high", "4.20")]
    assert a["price"] == "3.90" and "3.90" in a["tips"][0]["en"][1]  # not 3.9: the page compares the text
    assert (a["room"], a["room_total"]) == ("0.30", "360.00")
    assert [(c["price"], c["usable"]) for c in a["competitors"]] == [("3.95", True), ("4.15", True), ("3.35", False)]


def test_old_or_different_competitor_prices_are_not_compared():
    assert [c["en"] for c in MARKET.competitors("TB-750-BLU", "USD", TODAY)] == ["over 180 days old"]
    assert [c["en"] for c in MARKET.competitors("CT-SET3", "USD", TODAY)] == ["price includes freight"]
    assert "currency is USD" in MARKET.competitors("TB-500-BLU", "EUR", TODAY)[0]["en"]


@pytest.mark.parametrize("price", [None, "3.60", "3.61", "3.90", "4.20", "9.90"])
@pytest.mark.parametrize("last", [None, {"price": "3.10", "date": "2026-01-01"}])
def test_advice_never_goes_below_the_floor(price, last):
    product = ERP.get("products", "TB-500-BLU")
    a = advise({"id": "item1", "product": product, "quantity": 400, "price": price and Decimal(price)}, "USD", last, MARKET, TODAY)
    prices = [o["price"] for o in a["options"]] + [t["price"] for t in a["tips"] if t["price"]]
    prices += [t["say"].split("USD ")[1].split()[0] for t in a["tips"]]
    assert all(Decimal(p) >= Decimal("3.60") for p in prices)


def test_a_missing_price_gets_advice_and_a_person_chooses(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_no_price"]["message"])
    assert codes(r) == ["PRICE_NEEDED"] and r["draft"] is None  # advice is never applied by itself
    r = d.answer(r["number"], {"item1.price": r["advice"][0]["options"][1]["price"]})
    assert r["draft"]["lines"][0]["unit_price"] == "4.15"


def test_a_new_price_on_a_draft_is_checked_again(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    old = r["fingerprint"]
    for bad in ({"item1.price": "abc"}, {"item1.price": "0"}, {"customer": "C002"}, {"item2.price": "4"}):
        with pytest.raises(DeskError):
            d.answer(r["number"], bad)
    r = d.answer(r["number"], {"item1.price": "4.05"})
    assert r["draft"]["goods_total"] == "4860.00" and r["fingerprint"] != old
    assert codes(d.answer(r["number"], {"item1.price": "3.00"})) == ["PRICE_BELOW_FLOOR"]


def test_advice_stays_out_of_the_quotation(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    draft = json.dumps(r["draft"])
    assert r["advice"] and "Mockingbird" not in draft and "options" not in draft  # the PDF is made from the draft only
    assert "4 Price advice" in load_workbook(d.file(r["number"], "check-sheet.xlsx")).sheetnames


def test_check_sheet_shows_where_each_figure_came_from(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    rows = list(load_workbook(d.file(r["number"], "check-sheet.xlsx"))["1 Sources"].values)
    assert ("item1.price", "3.90", "message: 三塊九美金") in [x[:3] for x in rows]


def money_cells(book):
    """Every price and amount in the check sheet, but not the quantities, weights or percentages."""
    prices, freight, advice = book["2 Prices"], book["3 Freight"], book["4 Price advice"]
    cells = [row[i] for row in prices.iter_rows(min_row=3) for i in (3, 4, 5, 7)]
    cells += [row[1] for row in freight.iter_rows(min_row=3) if str(row[0].value).endswith("(USD)")]
    cells += [row[2] for row in advice.iter_rows(min_row=3)]
    return [c for c in cells if c.value is not None]


def test_check_sheet_money_shows_two_decimals_and_stays_a_number(tmp_path):
    d = desk(tmp_path)
    r = d.start(MAIN)
    book = load_workbook(d.file(r["number"], "check-sheet.xlsx"))
    cells = money_cells(book)
    assert len(cells) > 10
    for c in cells:
        assert c.data_type == "n" and isinstance(c.value, (int, float)), c.coordinate  # Excel can add it up
        assert c.number_format == "#,##0.00######", c.coordinate  # 3.90, and 3.905 is not shown as 3.91
    prices = book["2 Prices"]
    assert prices["D3"].value == 3.9 and prices["H3"].value == prices["H4"].value == 4680
    others = [prices["C3"], prices["G3"], *book["3 Freight"][3][1:4]]
    assert [c.number_format for c in others] == ["General"] * 5  # not money


def test_check_sheet_keeps_a_third_decimal_in_a_unit_price(tmp_path):
    d = desk(tmp_path)
    r = d.start(CASES["ask_no_price"]["message"])
    r = d.answer(r["number"], {"item1.price": "4.055"})
    cell = load_workbook(d.file(r["number"], "check-sheet.xlsx"))["2 Prices"]["D3"]
    assert cell.value == 4.055 and cell.number_format == "#,##0.00######"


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

@pytest.mark.parametrize("host, allowed", [
    ("127.0.0.1", True), ("127.0.0.1:8080", True), ("localhost:8080", True), ("LOCALHOST", True),
    ("evil.example", False), ("evil.example:8080", False), ("127.0.0.1.evil.example", False),
    ("localhost.evil.example:8080", False), ("", False), (None, False),
])
def test_web_answers_only_to_this_computers_names(tmp_path, host, allowed):
    """Another site can point its own name at 127.0.0.1. The browser then sends that name as the Host."""
    server = make_server(desk(tmp_path), 0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        for method, path in (("GET", "/"), ("GET", "/api/reader"), ("GET", "/files/x/quotation.pdf"), ("POST", "/api/start")):
            body = json.dumps({"message": MAIN}).encode() if method == "POST" else b""
            c = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            c.putrequest(method, path, skip_host=True)
            if host is not None:
                c.putheader("Host", host)
            c.putheader("Content-Type", "application/json")
            c.putheader("Content-Length", str(len(body)))
            c.endheaders(body)
            assert (c.getresponse().status != 403) == allowed, (method, path)
            c.close()
        assert any(tmp_path.iterdir()) == allowed
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("host, kind, length, status", [
    ("evil.example", "application/json", 50, 403), ("127.0.0.1", "text/plain", 50, 415),
    ("127.0.0.1", "application/json", 30_000, 413), ("127.0.0.1", "application/json", -1, 400),
    ("127.0.0.1", "application/json", "x", 400),
])
def test_a_refused_request_still_gets_its_whole_answer(tmp_path, host, kind, length, status):
    """The server closed the connection before it read the message. On Windows the answer was then sometimes lost."""
    server = make_server(desk(tmp_path), 0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as s:
            s.sendall(f"POST /api/start HTTP/1.1\r\nHost: {host}\r\nContent-Type: {kind}\r\nContent-Length: {length}\r\n\r\n".encode())
            if isinstance(length, int) and length > 0:
                assert not select.select([s], [], [], 0.2)[0], "answered before the message was read"
                s.sendall(b"x" * length)
            answer = b""
            while part := s.recv(4096):
                answer += part
        assert answer.split()[1] == str(status).encode()
    finally:
        server.shutdown()
        server.server_close()


def test_numbers_in_the_draft_table_do_not_touch():
    """In a narrow window 1,200 and 3.90 were shown as "1,2003.90". This checks the style only, not a real browser."""
    page = (ROOT / "quoting/page.html").read_text(encoding="utf-8")
    style = re.search(r"(?<=\s)\.n \{([^}]*)\}", page)[1]
    assert int(re.search(r"padding-left:(\d+)px", style)[1]) >= 8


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
