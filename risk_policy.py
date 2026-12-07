
from enum import Enum


# Define Risk Levels
class RiskLevel(Enum):
    READ = "READ"
    WRITE = "WRITE"
    SEND_DELETE = "SEND_DELETE"


# Define Tool Risks
TOOL_RISKS = {
    "query_sales": RiskLevel.READ,
    "search_kb": RiskLevel.READ,
    "fetch_api_data": RiskLevel.READ,
    "draft_email": RiskLevel.WRITE,
    "update_crm": RiskLevel.WRITE,
    "generate_report": RiskLevel.WRITE,
    "send_email": RiskLevel.SEND_DELETE,
    "delete_record": RiskLevel.SEND_DELETE
}
TOOL_RISKS["always_request_next_call"] = RiskLevel.WRITE
