# Working on this repository

This is a public-facing demo with fictional data. These rules are a short selection, adapted from
[Universal Development Standards 7.2.0](https://github.com/AsiaOstrich/universal-dev-standards) (CC BY 4.0).
The full set has over 150 standards. This small project uses four.

| Standard | Rule here |
|---|---|
| [Anti-hallucination](https://github.com/AsiaOstrich/universal-dev-standards/blob/main/core/anti-hallucination.md) | State only what the code, a test or a named source shows. Mark what is not verified. |
| [Verification evidence](https://github.com/AsiaOstrich/universal-dev-standards/blob/main/core/verification-evidence.md) | "Done" needs a command that was run and its result. Publish evaluation results as they are, also when they get worse. |
| [Testing](https://github.com/AsiaOstrich/universal-dev-standards/blob/main/core/testing-standards.md) | A new rule or a fixed bug comes with a test. Never change an expected result to make a test pass. |
| [Commit messages](https://github.com/AsiaOstrich/universal-dev-standards/blob/main/core/commit-message-guide.md) | `type: short summary`, for example `feat:`, `fix:`, `docs:` or `test:`. The body says why. |

## Rules of this project

- The AI only reads the message. Code does every lookup, rule and sum. A person approves.
- When something is not clear, ask. A wrong quotation is worse than an extra question.
- Price advice and competitor data are internal. They never go into the customer's PDF.
- No real customer data, names or keys in this repository, its commits or its issues.
- Change `README.md` and `README.zh-TW.md` together, and `DESIGN.md` and `DESIGN.zh-TW.md` together.

## Check before a commit

```bash
python -m pytest
python -m evals.run
```
