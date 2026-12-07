from dataclasses import dataclass

from database import check_run_budget, ensure_run, log_step
from risk_policy import RiskLevel, TOOL_RISKS
import tools


@dataclass(frozen=True)
class Approval:
    tool_name: str
    action_id: str
    approved: bool


TOOL_FUNCTIONS = {
    "query_sales": tools.query_sales,
    "search_kb": tools.search_kb,
    "fetch_api_data": tools.fetch_api_data,
    "draft_email": tools.draft_email,
    "send_email": tools.send_email,
    "update_crm": tools.update_crm,
    "delete_record": tools.delete_record,
    "generate_report": tools.generate_report,
    "always_request_next_call": tools.always_request_next_call,
}


def execute_tool(tool_name, action_id, approval=None, tool_args=None, run_id="run-001", tokens=0, user_id="demo-user"):
    """Execute a tool within the run's token, step, and cancellation limits."""
    tool_args = tool_args or {}
    ensure_run(run_id, user_id)
    check_run_budget(run_id, tokens)
    if tool_name not in TOOL_RISKS:
        log_step(run_id, action_id, "Validate requested action", tool_name, tool_args,
                 "Unknown tool rejected", tokens, "rejected")
        raise ValueError("Unknown tool")

    risk = TOOL_RISKS[tool_name]
    if risk == RiskLevel.SEND_DELETE and (
        approval is None
        or approval.approved is not True
        or approval.tool_name != tool_name
        or approval.action_id != action_id
    ):
        log_step(run_id, action_id, "Check required human approval", tool_name, tool_args,
                 "SEND_DELETE execution blocked: valid approval required", tokens, "blocked")
        print("[BLOCKED] Human approval required")
        raise PermissionError("SEND_DELETE execution blocked")

    if risk == RiskLevel.READ:
        print("[READ] Auto-approved")
    elif risk == RiskLevel.WRITE:
        print("[WRITE] Notification: Tool executed")
    else:
        print("[APPROVED] Human approval verified")
    try:
        result = TOOL_FUNCTIONS[tool_name](**tool_args)
    except Exception as error:
        log_step(run_id, action_id, "Execute approved action", tool_name, tool_args,
                 f"{type(error).__name__}: {error}", tokens, "error")
        raise
    log_step(run_id, action_id, "Execute requested action", tool_name, tool_args,
             result, tokens, "success")
    return result
