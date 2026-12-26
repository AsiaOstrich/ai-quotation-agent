# AI 自動報價

[English](README.md) | [一頁設計](DESIGN.zh-TW.md)

老闆打一句話，或用手機語音輸入，系統就查客戶和產品、加上 DHL 或海運運費，產出英文報價單 PDF。人核准後才能寄出。

**這是範例，不是客戶專案。** 公司、產品、價格和運費全部是虛構的。

![產生草稿](samples/screen-draft-zh.png)

有不清楚的地方，它會停下來問：

![停下來問](samples/screen-ask-zh.png)

## 會產出什麼

- `quotation.pdf`：給客戶的英文報價單，核准前有 DRAFT 浮水印。[看範例](samples/quotation-approved.pdf)
- `check-sheet.xlsx`：內部核對表，列出每個數字的來源。[看範例](samples/check-sheet.xlsx)

## 怎麼執行

需要 Python 3.11 以上。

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

## 測試結果（2026-12-26）

```bash
python -m pytest        # 全部測試
python -m evals.run     # 56 則測試訊息，使用存好的 AI 回答
python -m evals.run --replies evals/claude_code/round1.json   # 每則分開讀的回答，共 3 輪
```

在 Windows 上，請把 `python` 換成 `.venv\Scripts\python`。

| 讀訊息的方式 | 符合預期 | 錯報 |
|---|---|---|
| Claude Opus 5.6，每則訊息分開讀，第 1 輪 | 53 / 56 | 0 |
| 同上，第 2 輪 | 54 / 56 | 0 |
| 同上，第 3 輪 | 53 / 56 | 0 |
| Claude 模型，同一次對話讀完全部（較早的測試） | 56 / 56 | 0 |
| 替代程式，沒有 AI | 18 / 56 | 0 |

前三輪用 Claude Code，每則訊息開一個全新的工作階段。AI 只拿到提示詞、欄位格式和那一則訊息，看不到預期結果。提示詞、報價程式和預期結果都沒有為了這次測試修改，讀錯也沒有重跑。

不符合預期的都是**多問了問題**，沒有漏問：

| 測試訊息 | 發生幾輪 | 原因 |
|---|---|---|
| `ask_small_talk_and_end_date` | 3 / 3 | 把「一起出」當成額外交代 |
| `ask_two_colours_one_phrase` | 3 / 3 | 把「Sea freight to Sydney」當成額外交代 |
| `customer_by_city` | 2 / 3 | 產品名稱多抄了「一箱12個那個」，ERP 查不到 |

看這些數字時請注意：

- **測試量小，而且程式是照這些訊息改進的。** 最公平的是最後 16 則第一次跑的結果，由沒看過程式的另一個 AI 出題：錯報 0 則；10 則資訊完整的訊息，5 則直接產出草稿，另外 5 則多問了問題。改進後是 10 則中的 8 則，分開讀的 3 輪也都是 8 則。另外 2 則的預期結果是「要問」，所以在上表算符合預期。
- **0 則錯報不是保證。** 程式會核對 AI 讀到的數字，但 AI 如果漏讀一項產品、幣別或交代，目前不一定攔得住。這 3 輪沒有因此出錯，下一步會補上檢查。
- **還沒實際連過 API。** 回答來自真正的 Claude 模型，提示詞相同，但沒有經過這份程式的 API 連線。Claude Code 還會附加少量環境資訊，輸出格式的處理方式也可能不同。API 的程式只用本機的假伺服器測過。要實測請執行 `python -m evals.run --reader claude`。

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
- 登入和權限。頁面只在自己的電腦上開。
- 美金以外的幣別、折扣和總價。遇到會問人。

## 授權

[MIT](LICENSE)。這是示範作品，不提供後續維護。
