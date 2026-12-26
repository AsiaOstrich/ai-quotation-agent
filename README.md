# AI quotation agent

[中文說明](README.zh-TW.md) | [Design on one page](DESIGN.md)

The boss writes one sentence, or dictates it on a phone. The agent looks up the customer and products, adds DHL or sea freight, and makes an English quotation in PDF. A person approves it before it goes out.

**This is a sample, not a client project.** All companies, products, prices and freight rates are fictional.

![The agent makes a draft](samples/screen-draft-en.png)

When something is not clear, it stops and asks:

![The agent asks a question](samples/screen-ask-en.png)

## What you get

- `quotation.pdf`: the quotation for the customer. It has a DRAFT mark until a person approves it. [See one](samples/quotation-approved.pdf)
- `check-sheet.xlsx`: an internal file. It shows where each figure came from. [See one](samples/check-sheet.xlsx)

## Run it

You need Python 3.11 or later.

Mac or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m quoting
```

Windows (PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m quoting
```

Then open http://127.0.0.1:8080

This starts with a **stand-in that is not AI**. It uses keyword rules and only understands tidy sentences, like the ones on the page.

To read messages with real AI, sign in to the Claude API and choose a [Claude model](https://platform.claude.com/docs/en/about-claude/models/overview):

Mac or Linux:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
export QUOTE_MODEL="your model ID"
python -m quoting
```

Windows (PowerShell):

```powershell
ant auth login   # or set $env:ANTHROPIC_API_KEY
$env:QUOTE_MODEL = "your model ID"
.venv\Scripts\python -m quoting
```

Each message then costs a small API fee. Only the message goes to the API. ERP data and prices do not.

## Test results (26 December 2026)

```bash
python -m pytest        # all tests
python -m evals.run     # 56 test messages with saved AI answers
python -m evals.run --replies evals/claude_code/round1.json   # each message read separately, 3 rounds
```

On Windows, write `.venv\Scripts\python` in place of `python`.

| Reader | Expected result | Wrong quotes |
|---|---|---|
| Claude Opus 5.6, each message read separately, round 1 | 53 of 56 | 0 |
| The same, round 2 | 54 of 56 | 0 |
| The same, round 3 | 53 of 56 | 0 |
| Claude model, all messages in one session (earlier test) | 56 of 56 | 0 |
| Stand-in without AI | 18 of 56 | 0 |

The first three rounds used Claude Code, with a new session for each message. The AI got only the prompt, the answer format and that one message. It could not see the expected result. The prompt, the quotation code and the expected results were not changed for this test, and no wrong reading was tried again.

Every miss was **an extra question**. No needed question was left out:

| Test message | Rounds | Cause |
|---|---|---|
| `ask_small_talk_and_end_date` | 3 of 3 | Read "一起出" (ship together) as an extra request |
| `ask_two_colours_one_phrase` | 3 of 3 | Read "Sea freight to Sydney" as an extra request |
| `customer_by_city` | 2 of 3 | Copied a remark about cartons into the product name, so the ERP search found nothing |

Please read these numbers with care:

- **The test set is small, and I improved the program with it.** The fairest check is the last 16 messages, on the first try. They were written by another AI that had not seen the program. There was no wrong quote. 5 of the 10 complete messages went straight to a draft. The other 5 got an extra question. After improvements it is 8 of 10, and also 8 in each of the three separate rounds. The other 2 are expected to get a question, so the table counts them as correct.
- **Zero wrong quotes is not a guarantee.** The code checks the figures the AI reads. If the AI misses a product, a currency or a request, the code may not notice. That did not cause an error in these rounds. A check for this is the next step.
- **The live API connection is not tested.** The answers come from a real Claude model with the same prompt, but not through the API code here. Claude Code also adds a little information about its environment, and may handle the answer format differently. The API code is tested only with a fake local server. Run `python -m evals.run --reader claude` to test it.

## Connect your ERP

The agent uses five methods in `quoting/erp.py`. Write one class that calls your system. Nothing else changes. For example, with a .NET Web API:

| Method | Example request |
|---|---|
| `seller()` | `GET /api/company` |
| `find_customers(words)` | `GET /api/customers?q=...` |
| `find_products(words)` | `GET /api/products?q=...` |
| `get(kind, code)` | `GET /api/customers/{code}`, `GET /api/products/{code}` |
| `last_price(customer, product)` | `GET /api/prices/last?customer=...&product=...` |

Read-only access is enough. The sample never writes to the ERP.

## Not in this sample

- Real ERP, real DHL rates, email, and voice to text.
- Login and user roles. The page opens only on your own computer.
- Currencies other than USD, and discounts or total prices. It asks a person about these.

## License

[MIT](LICENSE). This is a demo and is not maintained.
