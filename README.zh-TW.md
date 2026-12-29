# AI 自動報價

[English](README.md) | [一頁設計](DESIGN.zh-TW.md)

老闆打一句話，或用手機語音輸入，系統就查客戶和產品、加上 DHL 或海運運費，產出英文報價單 PDF。人核准後才能寄出。

**這是範例，不是客戶專案。** 公司、產品、價格和運費全部是虛構的。

![產生草稿](samples/screen-draft-zh.png)

老闆還會看到只給內部用的**售價建議**：三個價格（較容易成交、建議、利潤較高）、競品價格，以及銷售心理學建議。要不要採用由人決定。

有不清楚的地方，它會停下來問：

![停下來問](samples/screen-ask-zh.png)

## 會產出什麼

- `quotation.pdf`：給客戶的英文報價單，核准前有 DRAFT 浮水印。[看範例](samples/quotation-approved.pdf)
- `check-sheet.xlsx`：內部核對表，列出每個數字的來源，以及售價建議。[看範例](samples/check-sheet.xlsx)

## 怎麼執行

需要 Python 3.11 以上。先下載專案：

```bash
git clone https://github.com/AsiaOstrich/ai-quotation-agent.git
cd ai-quotation-agent
```

Mac 或 Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m quoting
```

Windows（PowerShell）：

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m quoting
```

接著打開 http://127.0.0.1:8080

這樣啟動的是**替代程式，不是 AI**。它只用關鍵字規則，看得懂像頁面範例那樣工整的句子。

要用真正的 AI 讀訊息，請登入 Claude API，並選一個 [Claude 模型](https://platform.claude.com/docs/en/about-claude/models/overview)：

Mac 或 Linux：

```bash
ant auth login   # 或設定 ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
export QUOTE_MODEL="模型 ID"
python -m quoting
```

Windows（PowerShell）：

```powershell
ant auth login   # 或設定 $env:ANTHROPIC_API_KEY
$env:QUOTE_MODEL = "模型 ID"
.venv\Scripts\python -m quoting
```

之後每則訊息會有少量 API 費用。只有訊息會送到 API，ERP 資料和價格不會。

## 測試結果（2026-12-26 到 12-29）

```bash
python -m pytest        # 全部測試
python -m evals.run     # 56 則測試訊息，使用存好的 AI 回答
python -m evals.run --replies evals/claude_code/round1.json   # 每則分開讀的回答，共 3 輪
```

重新開啟終端機後，Mac 或 Linux 要先執行 `source .venv/bin/activate`。在 Windows 上，請把 `python` 換成 `.venv\Scripts\python`。

已在 macOS 27.3（Apple M4、Python 3.15）照上面的步驟安裝並實際操作，也在 Windows 11（Python 3.14）照步驟安裝並實際操作中英文頁面，並在 Linux 用 Python 3.11 和 3.13 跑過測試。核對表已在 macOS 和 Windows 用 Excel 打開檢查過。透過 Claude API 用真正的 AI 讀取，只在 macOS 上測過，Windows 和 Linux 還沒測。

### 沒看過的新訊息：最公平的成績

另一個 AI 沒看過程式和舊題目，依商業規則出了 40 則新訊息。題目和預期結果先提交到 git，再跑第一次，之後程式沒有為它們修改。後來修正了幣別和快遞用字的誤判（例如把「Europe」當成歐元），用同一批存好的回答重新評分，每一則的結果都沒變。

| 項目 | 第一次，用 Claude Code（12-26） | 後來跑一輪，透過 Claude API（12-29） |
|---|---|---|
| 錯報 | 0 / 40 | 0 / 40 |
| 該問的有問 | 16 / 16 | 16 / 16 |
| 資訊完整，直接產出草稿 | 13 / 24 | 13 / 24 |
| 完全符合預期 | 28 / 40 | 27 / 40 |

意思是：**這 40 則沒有報錯，但資訊完整的訊息，大約一半會多問。** 第一次有 12 則不符合，都是多問：

- 4 則是閒聊、清單編號或改掉的舊數量裡的數字，例如「分機 308」。這是漏讀檢查造成的：關掉它，是 32 / 40，同樣 0 則錯報。所以在這一批裡，它只增加了問題，沒有攔到錯誤。保留它，是因為報錯價比多問一句更貴。
- 2 則是用箱數說數量，例如「20 箱，一箱 50 組」。
- 1 則是英文日期「15 January 2027」。
- 5 則是錯字、口語說法或不必要的提問，例如「漢保」「大的那支」。

透過 API 的那一輪，不符合的是同樣 12 則，再加上 `ask_quantity_guess`：除了該問的數量，還多問了客戶是誰。只差 1 則，不足以判斷哪種方式比較好。

第一次的結果可以重跑評分：`python -m evals.run --cases evals/cases_new.json --replies evals/claude_code/new_messages.json`

### 開發時用的 56 則訊息

| 讀訊息的方式 | 符合預期 | 錯報 |
|---|---|---|
| Claude Opus 5.6，每則訊息分開讀，第 1 輪 | 53 / 56 | 0 |
| 同上，第 2 輪 | 54 / 56 | 0 |
| 同上，第 3 輪 | 53 / 56 | 0 |
| 同一個模型，透過 Claude API，只跑 1 輪（12-29） | 52 / 56 | 0 |
| Claude 模型，同一次對話讀完全部（較早的測試） | 56 / 56 | 0 |
| 替代程式，沒有 AI | 18 / 56 | 0 |

前三輪用 Claude Code，每則訊息開一個全新的工作階段。AI 只拿到提示詞、欄位格式和那一則訊息，看不到預期結果。提示詞、報價程式和預期結果都沒有為了這次測試修改，讀錯也沒有重跑。

這三輪不符合預期的都是**多問了問題**，沒有漏問：

| 測試訊息 | 發生幾輪 | 原因 |
|---|---|---|
| `ask_small_talk_and_end_date` | 3 / 3 | 把「一起出」當成額外交代 |
| `ask_two_colours_one_phrase` | 3 / 3 | 把「Sea freight to Sydney」當成額外交代 |
| `customer_by_city` | 2 / 3 | 產品名稱多抄了「一箱12個那個」，ERP 查不到 |

透過 API 的那一輪，不符合的是另外 4 則，也都是多問：`ask_quantity_range`、`courier_with_cc`、`valid_until_a_date`、`no_punctuation_correction`。差一兩則，不足以判斷哪種方式比較好。

看這些數字時請注意：

- **測試量小，全部由 AI 出題，不是真實老闆的訊息。** 這 56 則還用來改進過程式，其中較公平的是最後 16 則第一次跑的結果，由沒看過程式的另一個 AI 出題：錯報 0 則；10 則資訊完整的訊息，5 則直接產出草稿，另外 5 則多問了問題。改進後是 10 則中的 8 則，分開讀的 3 輪也都是 8 則。另外 2 則的預期結果是「要問」，所以在上表算符合預期。
- **0 則錯報不是保證。** AI 讀到的數字，程式會核對；AI 可能漏讀的內容，程式也會找，例如沒用到的數字、其他幣別、另一種運送方式，以及「直接寄出」這類交代。我故意改壞 AI 的回答來測試，8 種情況都會停下來問。但它靠固定的字詞清單，清單以外的說法可能漏掉，例如沒有數字的產品。
- **兩種已知的 AI 讀錯，程式抓不到，會產出錯的草稿。** 兩種都實際重現過，所以核准前請對照原訊息：
  - 訊息有兩項產品，AI 把它們的數量或價格對調。每個數字都在訊息裡，程式看不出配錯產品。
  - AI 漏掉一項產品，而那項產品後面有「sorry」、「不是」這類字。程式會把前面的數字當成已更正的舊數字，可能不會問。
- **漏讀檢查是在 3 輪之後加的。** 用同一批存好的回答重新評分，結果仍是 53、54、53，沒有變多問。檢查也是對照這 56 則調整的，新訊息的多問情況見上方。
- **API 只測過一次，而且只在 macOS 上。** 2026-12-29 兩組訊息各跑一輪，沒有重跑任何一則。這次的回答沒有存在這裡，所以不能像其他成績那樣重新評分。96 則合計約 1.02 美元，由帳戶餘額的前後差額算出。其他成績來自真正的 Claude 模型，提示詞相同，但用的是 Claude Code。它會附加少量環境資訊，輸出格式的處理方式也可能不同。要自己測請執行 `python -m evals.run --reader claude`，會產生費用。

## 售價建議怎麼來

全部由程式計算，不用 AI，也不會出現在給客戶的 PDF。

| 內容 | 做法 |
|---|---|
| 三個價格 | 取定價、這家客戶的上次成交價、競品中位數，三者的最低、中間和最高值。不會低於底價 |
| 競品價格 | 由人整理在 `data/competitors.json`，每筆有日期和來源。超過 180 天、規格不同、含運費或幣別不同的會標示原因，不列入比較 |
| 數量級距 | 公司自己訂在 `data/pricing_rules.json` |
| 銷售心理學 | 三種固定手法，附上可用的英文說法和證據來源 |

| 手法 | 證據有多強 |
|---|---|
| 先開較高的價格 | [2025 年統合分析，90 項研究](https://ink.library.smu.edu.sg/lkcsb_research/7752)：先出價的一方結果較好，但開價太高會增加談不成的機會 |
| 用數量換降價 | [哈佛談判課程的實務建議](https://www.pon.harvard.edu/daily/negotiation-skills-daily/four-strategies-for-making-concessions)，不是實驗數據 |
| 尾數定價 | [三個零售實驗](https://www.doi.org/10.1023/A:1023581927405)都提高了需求。對外銷採購不一定有效 |

- 競品公司、價格和數量規則全部是虛構的。這些建議**沒有經過真實成交驗證**。
- 研究結果是依摘要整理，沒有讀全文。
- 不使用假急迫、假原價或捏造的競品價。
- 系統沒有成本資料，所以只能算出離底價多遠，不能算利潤。

## 接上你的 ERP

系統只用 `quoting/erp.py` 裡的五個方法。寫一個類別去呼叫你的系統就好，其他都不用改。以 .NET Web API 為例：

| 方法 | 請求範例 |
|---|---|
| `seller()` | `GET /api/company` |
| `find_customers(words)` | `GET /api/customers?q=...` |
| `find_products(words)` | `GET /api/products?q=...` |
| `get(kind, code)` | `GET /api/customers/{code}`、`GET /api/products/{code}` |
| `last_price(customer, product)` | `GET /api/prices/last?customer=...&product=...` |

只需要讀取權限，範例不會寫入 ERP。

## 範例沒有做的

- 真正的 ERP、真正的 DHL 運價、寄信、語音轉文字。
- 自動上網收集競品價格。
- 登入和權限。頁面只在自己的電腦上開。
- 美金以外的幣別、折扣和總價。遇到會問人。

## 開發方式

開發規則在 [CLAUDE.md](CLAUDE.md)，精選自 [Universal Development Standards](https://github.com/AsiaOstrich/universal-dev-standards)。

## 授權

[MIT](LICENSE)。這是示範作品，不提供後續維護。
