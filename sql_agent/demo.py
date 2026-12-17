"""Offline demo: walks through the full agent loop with scripted model answers.

No API key or internet needed, so it is a safe backup for a live interview.
The SQL still runs against the real sample database.

  python -m sql_agent.demo
"""

from datetime import date

from .agent import SQLQueryAgent, format_table
from .db_setup import DEFAULT_DB, build_database
from .llm import ScriptedLLM

REQUEST = "Show me our top 5 customers last month"
USER_ANSWERS = ["By revenue", "The previous calendar month"]


def main():
    db = build_database(DEFAULT_DB)
    today = date.today()

    script = [
        {"status": "clarify",
         "question": "Should 'top customers' be ranked by revenue or by number of orders?",
         "options": ["By revenue", "By number of orders"]},
        {"status": "clarify",
         "question": "Does 'last month' mean the previous calendar month or the last 30 days?",
         "options": ["The previous calendar month", "The last 30 days"]},
        {"status": "ready",
         "interpretation": "The 5 customers with the highest revenue from completed orders "
                           "placed in the previous calendar month."},
        {"sql": (
            "SELECT c.name AS customer,\n"
            "       COUNT(DISTINCT o.order_id) AS orders,\n"
            "       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue\n"
            "FROM customers c\n"
            "JOIN orders o ON o.customer_id = c.customer_id\n"
            "JOIN order_items oi ON oi.order_id = o.order_id\n"
            "WHERE o.status = 'completed'\n"
            "  AND o.order_date >= date('now', 'start of month', '-1 month')\n"
            "  AND o.order_date <  date('now', 'start of month')\n"
            "GROUP BY c.customer_id\n"
            "ORDER BY revenue DESC\n"
            "LIMIT 5"),
         "explanation": "Adds up completed-order revenue per customer for last calendar month "
                        "and lists the top 5."},
    ]
    answers = iter(USER_ANSWERS)

    def ask_user(question):
        reply = next(answers)
        print(f"{question}{reply}")
        return reply

    agent = SQLQueryAgent(ScriptedLLM(script), db, ask_user=ask_user, today=today)
    print(f"You: {REQUEST}")
    result = agent.run(REQUEST)
    print(f"\nSQL:\n{result.sql}\n\n{result.explanation}\n")
    print(format_table(result.columns, result.rows))


if __name__ == "__main__":
    main()
