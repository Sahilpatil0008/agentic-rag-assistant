"""Text-to-SQL agent."""
from pydantic import BaseModel

from app.agents.prompts import messages
from app.services.run_context import RunContext


class SqlQuery(BaseModel):
    sql: str


async def write_sql(ctx: RunContext, question: str, schema: str, previous: list[tuple[str, str]]) -> str:
    """Write one SQLite SELECT. `previous` holds (sql, problem) pairs so the model can correct itself."""
    feedback = "".join(f"\nThis query did not work: {sql}\nProblem: {problem}" for sql, problem in previous[-2:])
    prompt = (f"{schema}\n\nQuestion: {question}{feedback}\n\n"
              "TASK: Write one SQLite SELECT query that answers the question.\n"
              "- Use only the tables and columns above, and filter with the exact stored values shown.\n"
              "- Dates are stored as 'YYYY-MM-DD' text. Use strftime('%m', col) or ranges for months.\n"
              "- Select the columns that identify each result as well as the measured value.\n"
              "- Never rename a stored column. If no column holds what is asked, select the closest ones as they are.\n"
              "- Give every calculated column a clear alias. Use GROUP BY, ORDER BY and LIMIT for rankings.\n"
              "- Only join tables when the question needs both.")
    return (await ctx.llm_json(messages(prompt), SqlQuery, 250)).sql
