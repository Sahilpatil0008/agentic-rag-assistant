# Evaluation

`evaluation/datasets/eval_questions.json` holds 36 questions about the sample files, with answers checked by hand and, for
figures, by SQL.

| Category | Questions | Tests |
| --- | --- | --- |
| Simple | 8 | One fact from one file |
| Multi-hop | 8 | Facts from different places, or one answer needed to find the next |
| Cross-source | 6 | A file plus the public web. Skipped unless web search is allowed. |
| Database | 8 | Counts, sums, rankings and joins |
| Unanswerable | 6 | The right result is to say that the evidence is missing |

## Run it

Load the sample files, then choose **Run evaluation** on the Analytics page. Or stop the app and use the command line:

```bash
evaluation/scripts/run_eval.sh
```

Results are stored in the database, shown under Analytics, and written to `evaluation/results/` by the command line. Add
`--web` for the cross-source questions, or `--category` and `--ids` for a part of the set.

## The baseline

One vector search, the same number of passages, one answer. It uses the same models, prompt, files and embeddings, and
CSV and PDF tables are indexed as text so it can see the same data. Differences therefore come from the workflow.

Web search is used only for the cross-source questions, because the public web could answer some of the questions that are
meant to be unanswerable. The baseline has no web tool, so it can earn at most the document half of those.

## Metrics

No model grades another model. Every score is calculated by code in `backend/app/evaluation/metrics.py`.

| Metric | Definition |
| --- | --- |
| Accuracy | Share of the required facts that appear in the answer. For unanswerable questions, 1 if the system declines and 0 otherwise. |
| Citation precision | Share of cited evidence that comes from a file known to hold the answer |
| Citation coverage | Share of claims with a citation to evidence that exists |
| Retrieval relevance | Share of the needed files that reached the answer writer |
| Steps, searches, retries, time, tokens, cost | Measured on the run |

## What the numbers can and cannot tell you

- Accuracy checks for required facts. It does not penalise an extra wrong sentence.
- Database questions favour the agent by design, because the baseline has no SQL tool.
- The question set is small and was written for these sample files. Prompts were adjusted on some of the same questions
  during development, so treat the scores as a regression check, not as expected accuracy on your files. Add your own
  questions to the JSON file to measure that.
