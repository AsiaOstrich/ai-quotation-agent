# AI quotation agent

[中文說明](README.zh-TW.md) | [Design on one page](DESIGN.md)

The boss writes one sentence, or dictates it on a phone. The agent looks up the customer and products, adds DHL or sea freight, and makes an English quotation in PDF. A person approves it before it goes out.

**This is a sample, not a client project.** All companies, products, prices and freight rates are fictional.

![The agent makes a draft](samples/screen-draft-en.png)

The boss also sees **price advice** for internal use only: three prices (easier to win, suggested, more profit), competitor prices and selling psychology tips. A person decides whether to use it.

When something is not clear, it stops and asks:

![The agent asks a question](samples/screen-ask-en.png)

## What you get

- `quotation.pdf`: the quotation for the customer. It has a DRAFT mark until a person approves it. [See one](samples/quotation-approved.pdf)
- `check-sheet.xlsx`: an internal file. It shows where each figure came from, and the price advice. [See one](samples/check-sheet.xlsx)

## Run it

You need Python 3.11 or later. First get the project:

```bash
git clone https://github.com/AsiaOstrich/ai-quotation-agent.git
cd ai-quotation-agent
```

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

## Test results (26 to 29 December 2026)

```bash
python -m pytest        # all tests
python -m evals.run     # 56 test messages with saved AI answers
python -m evals.run --replies evals/claude_code/round1.json   # each message read separately, 3 rounds
```

In a new terminal on Mac or Linux, run `source .venv/bin/activate` first. On Windows, write `.venv\Scripts\python` in place of `python`.

Installed with the steps above and used by hand on macOS 27.3 (Apple M4, Python 3.15). Also installed with the steps above and used by hand on Windows 11 (Python 3.14), with the Chinese and English pages. The tests also ran on Linux with Python 3.11 and 3.13. The check sheet was opened in Excel on both macOS and Windows. Reading with real AI through the Claude API was tested on macOS only. It is not tested on Windows or Linux yet.

### New messages: the fairest result

Another AI, which had not seen the program or the older messages, wrote 40 new messages from the business rules. The messages and expected results went into git before the first run. The program was not changed for them afterwards. A later fix stopped false currency and courier matches, such as "Europe" read as euro. Grading the same saved answers again gave the same result for every message.

| | First run, with Claude Code (26 December) | One later run, through the Claude API (29 December) |
|---|---|---|
| Wrong quotes | 0 of 40 | 0 of 40 |
| Needed questions asked | 16 of 16 | 16 of 16 |
| Complete messages that went straight to a draft | 13 of 24 | 13 of 24 |
| Exactly as expected | 28 of 40 | 27 of 40 |

In short: **no wrong quote in these 40, but about half of the complete messages got an extra question.** All 12 misses of the first run were extra questions:

- 4 came from numbers in small talk, a numbered list, or an old quantity the boss had changed, such as "extension 308". The check for missed words caused these. Without it the result is 32 of 40, also with no wrong quote. So in this set it only added questions and caught no error. I keep it because a wrong price costs more than one more question.
- 2 gave the quantity in cartons, such as "20 cartons of 50".
- 1 was an English date, "15 January 2027".
- 5 were typing mistakes, spoken wording, or a question that was not needed.

The API run missed the same 12, and also `ask_quantity_guess`, where it asked about the customer as well as the quantity. A difference of one message is too small to say that one way is better.

Grade the first run again with `python -m evals.run --cases evals/cases_new.json --replies evals/claude_code/new_messages.json`

### The 56 messages used during development

| Reader | Expected result | Wrong quotes |
|---|---|---|
| Claude Opus 5.6, each message read separately, round 1 | 53 of 56 | 0 |
| The same, round 2 | 54 of 56 | 0 |
| The same, round 3 | 53 of 56 | 0 |
| The same model through the Claude API, one round (29 December) | 52 of 56 | 0 |
| Claude model, all messages in one session (earlier test) | 56 of 56 | 0 |
| Stand-in without AI | 18 of 56 | 0 |

The first three rounds used Claude Code, with a new session for each message. The AI got only the prompt, the answer format and that one message. It could not see the expected result. The prompt, the quotation code and the expected results were not changed for this test, and no wrong reading was tried again.

Every miss in these three rounds was **an extra question**. No needed question was left out:

| Test message | Rounds | Cause |
|---|---|---|
| `ask_small_talk_and_end_date` | 3 of 3 | Read "一起出" (ship together) as an extra request |
| `ask_two_colours_one_phrase` | 3 of 3 | Read "Sea freight to Sydney" as an extra request |
| `customer_by_city` | 2 of 3 | Copied a remark about cartons into the product name, so the ERP search found nothing |

The API round had 4 other misses, also all extra questions: `ask_quantity_range`, `courier_with_cc`, `valid_until_a_date` and `no_punctuation_correction`. A difference of one or two messages is too small to say that one way is better.

Please read these numbers with care:

- **The test sets are small. AI wrote all the messages, not real owners.** I also improved the program with these 56. A fairer part is the last 16 messages, on the first try. They were written by another AI that had not seen the program. There was no wrong quote. 5 of the 10 complete messages went straight to a draft. The other 5 got an extra question. After improvements it is 8 of 10, and also 8 in each of the three separate rounds. The other 2 are expected to get a question, so the table counts them as correct.
- **Zero wrong quotes is not a guarantee.** The code checks the figures the AI reads. It also looks for what the AI may have missed: unused numbers, other currencies, another way of shipping, and orders such as "send it now". I broke the AI's answers on purpose in 8 ways, and each time the system stopped to ask. But this uses fixed word lists. It can miss other wording, such as a product with no number.
- **The code cannot catch two known kinds of AI misreading. The draft is then wrong.** I reproduced both, so compare the draft with the message before you approve:
  - The message has two products, and the AI swaps their quantities or prices. Every number is in the message, so the code cannot see that it belongs to the other product.
  - The AI leaves out a product, and a word such as "sorry" or 「不是」 comes after it. The code takes the earlier numbers as corrected ones and may not ask.
- **The check for missed words was added after the 3 rounds.** Grading the same saved answers again still gives 53, 54 and 53, with no more extra questions. I also adjusted the check with these 56 messages, and the new messages above show how often it asks too much.
- **The API was tested once, on macOS only.** Each set ran for one round on 29 December 2026, and no message was tried again. The answers are not saved here, so you cannot grade them again without paying for a new run. The 96 messages cost about US$1.02 in total, worked out from the account balance before and after. The other results come from a real Claude model with the same prompt, but through Claude Code. That adds a little information about its environment, and may handle the answer format differently. To run it yourself, use `python -m evals.run --reader claude`. This costs money.

## Where the price advice comes from

Code works out all of it, without AI. It never appears in the customer's PDF.

| Part | How it works |
|---|---|
| Three prices | The lowest, middle and highest of: list price, this customer's last price, and the middle competitor price. Never below the floor price |
| Competitor prices | A person keeps them in `data/competitors.json`, each with a date and a source. A price is shown but not compared if it is over 180 days old, for a different product, includes freight, or is in another currency |
| Volume steps | The company sets them in `data/pricing_rules.json` |
| Selling psychology | Three fixed methods, each with an English sentence to use and the source of the evidence |

| Method | How strong the evidence is |
|---|---|
| Open with the higher price | [A 2025 meta-analysis of 90 studies](https://ink.library.smu.edu.sg/lkcsb_research/7752): the side that opens does better, but a very high opening means more failed deals |
| Trade a lower price for a bigger order | [Practical advice from Harvard's negotiation program](https://www.pon.harvard.edu/daily/negotiation-skills-daily/four-strategies-for-making-concessions), not test data |
| Price ending in 9 | Raised demand in [three retail experiments](https://www.doi.org/10.1023/A:1023581927405). It may not work on trade buyers |

- The competitors, their prices and the volume rules are fictional. **No real sale has tested this advice.**
- I took the research results from summaries, not from the full papers.
- It uses no false urgency, no false "original price" and no invented competitor offer.
- There is no cost data, so it shows the distance to the floor price, not the profit.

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
- Collecting competitor prices from the web.
- Login and user roles. The page opens only on your own computer.
- Currencies other than USD, and discounts or total prices. It asks a person about these.

## How it is developed

The working rules are in [CLAUDE.md](CLAUDE.md), a selection from [Universal Development Standards](https://github.com/AsiaOstrich/universal-dev-standards).

## License

[MIT](LICENSE). This is a demo and is not maintained.
