# Workflow

```mermaid
flowchart TD
  S([Question]) --> C[Classifier]
  C -- simple --> R[Router]
  C -- multi-hop --> P[Planner] --> D[Decomposer] --> R
  R -- documents --> DR[Document search] --> G[Grader]
  R -- database --> DB[SQL query] --> G
  R -- web --> W[Web search] --> G
  G -- weak, retries left --> Q[Query rewriter] --> R
  G -- next sub-question --> R
  R -- all done or limit reached --> A[Aggregator]
  A --> N[Answer writer]
  N -- evidence exists --> V[Verifier] --> E([Answer])
  N -- no evidence --> E
```

| Node | Uses the model | What it does |
| --- | --- | --- |
| Classifier | yes | Decides simple or multi-hop and picks a first source. Resolves "it" and "that" in follow-up questions. |
| Planner | yes | Splits the question into the fewest sub-questions, each with a source and its dependencies |
| Decomposer | no | Removes duplicates, enforces the limit, repairs dependencies |
| Router | only for dependent questions | Checks budgets, fills in earlier answers, sends the task to its tool |
| Document search | no | Hybrid search and reranking |
| SQL query | yes | Writes SQL, validates it, runs it read-only, and corrects it once if it fails |
| Web search | no | Searches, downloads up to four pages, keeps the closest passages |
| Grader | yes | Scores the evidence and decides whether it answers the sub-question |
| Query rewriter | yes | New wording or a different source. Never repeats a failed search. |
| Aggregator | no | Removes duplicates and assigns citation numbers |
| Answer writer | yes | Writes the cited answer. Skipped when no evidence passed. |
| Verifier | yes | Checks each claim, corrects citations, removes unsupported claims, reports contradictions |

## Evidence score

`signals = 0.45 × relevance + 0.30 × term coverage + 0.25 × source reliability`

For time-sensitive web questions, recency contributes 20 percent. The final score is half signals and half the model's
judgement of whether the question is answered. Evidence passes when the model says yes **and** the score reaches
`EVIDENCE_THRESHOLD` (0.5). Evidence below `MIN_RELEVANCE` is rejected without a model call.

The score is a routing signal, not a probability that the answer is true.

## Limits

| Limit | Default | When it is reached |
| --- | --- | --- |
| Sub-questions | 5 | Extra ones are dropped |
| Retries per sub-question | 2 | The sub-question is marked as not answered |
| Searches | 15 | Research stops |
| Model calls | 30 | Research stops, with 2 calls held back for the answer |
| Tokens | 60,000 | Research stops, with 4,000 held back for the answer |
| Time | 900 s | Research stops after the current step, then the answer is written |
| Cost | $1.00 | Applies only if you set token prices |

When research stops early, the answer uses the evidence found so far and says that it stopped. If no model call is left,
the best evidence sentences are quoted word for word.

## Run states

`queued` → `running` → one of:

| State | Meaning |
| --- | --- |
| `completed` | Every sub-question was answered |
| `partial` | Some were not, and the answer says which |
| `insufficient` | No answer could be supported |
| `failed`, `cancelled`, `interrupted` | Did not finish. Can be resumed from the last completed step. |
