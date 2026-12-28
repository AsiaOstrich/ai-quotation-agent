# Design on one page

[中文](DESIGN.zh-TW.md)

**Goal.** The boss says a price in one sentence. The export team gets an English quotation that is ready to check and approve.

## Flow

```mermaid
flowchart LR
  A[Message] --> B[AI reads it]
  B --> C[Code checks it with ERP and freight rates]
  C -->|not sure| D[Ask a person] --> C
  C -->|all clear| E[Draft PDF + check sheet]
  C --> P[Price advice, internal] -.->|a person chooses| C
  E --> F[A person approves] --> G[Final PDF]
```

## Who does what

| Part | Work | File |
|---|---|---|
| AI | Turns the message into fields, and copies the exact words for each figure | `quoting/reader.py` |
| Code | Checks each figure against the message, finds the customer and product, applies the price rules, adds freight | `engine.py`, `numbers.py`, `freight.py` |
| Code | Looks for what the AI missed: unused numbers, other currencies, other orders | `missed.py` |
| Code | Price advice from the list price, last price and competitor prices. Internal only | `pricing.py` |
| ERP | Customers, products, last prices. Behind one interface of five methods | `erp.py` |
| Person | Answers questions, approves, sends the PDF | `page.html`, `desk.py` |

The AI never sees ERP data, freight rates or competitor prices. It does no arithmetic. It cannot approve or send.

## When it stops and asks

- The customer or product is not clear, or not in the ERP.
- The quantity, price or freight is missing, or the figure is not in the message.
- The price is below the lowest price, or over 30% away from the list price.
- The order is below the minimum, the customer is on hold, or the product is discontinued.
- There is no freight rate, the rate is old, or the load is too heavy.
- A number, currency or way of shipping in the message does not match what the AI read.
- The draft is from another day. It is worked out again before approval.
- The message asks for something the quotation has no place for, such as a logo or "send it now".

## Acceptance criteria

Agree on these with the client before work starts.

| # | Criterion | In this sample |
|---|---|---|
| 1 | No wrong quote: no draft has a wrong customer, product, figure or total | 0 of 40 new messages, and 0 of 56 development messages in each of 3 rounds |
| 2 | Every message that needs a question gets one | 16 of 16 new messages, 36 of 36 development messages |
| 3 | No final PDF without a named person's approval | Tested |
| 4 | Every figure shows its source: message, ERP, or a person | Check sheet, page 1 |
| 5 | Staff time for each quotation, before and after | Not measured. Needs the client's real work |

Criterion 1 matters most. An extra question costs a minute. A wrong quotation can cost an order.
