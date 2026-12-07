from uuid import uuid4

from database import (
    BudgetExceeded,
    MAX_RUNS_PER_USER_PER_HOUR,
    MAX_STEPS_PER_RUN,
    RateLimitExceeded,
    get_usage,
    mark_run_complete,
    start_run,
)
from executor import execute_tool


def run_demo():
    stamp = uuid4().hex[:8]
    user_id = f"cost-demo-{stamp}"
    print("\n===== TASK 4: COST CONTROL DEMO =====\n")
    for index in range(1, MAX_RUNS_PER_USER_PER_HOUR + 2):
        run_id = f"cost-run-{stamp}-{index}"
        try:
            start_run(user_id, run_id)
        except RateLimitExceeded as error:
            print(f"Run {index} in one hour -> 429 | {error}")
            continue
        execute_tool("query_sales", f"step-{index}", run_id=run_id, user_id=user_id, tokens=1000)
        mark_run_complete(run_id)
        print(f"Run {index}: completed")

    runaway_user = f"runaway-demo-{stamp}"
    runaway_id = f"runaway-{stamp}"
    start_run(runaway_user, runaway_id)
    step = 0
    while True:
        try:
            step += 1
            execute_tool(
                "always_request_next_call", f"loop-{step}", run_id=runaway_id,
                user_id=runaway_user, tokens=1,
            )
        except BudgetExceeded:
            step -= 1
            print(f"Runaway loop stopped at step {step} (budget_exceeded)")
            break
    print("\n===== GET /usage DATA =====")
    print(get_usage(user_id))


if __name__ == "__main__":
    run_demo()
