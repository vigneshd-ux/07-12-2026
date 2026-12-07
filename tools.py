
def query_sales():
    return "Sales data retrieved successfully"


def search_kb():
    return "Knowledge base search completed"


def fetch_api_data():
    return "API data fetched successfully"


def draft_email():
    return "Email draft created successfully"


def send_email(to):
    return {
        "message": "Email sent successfully (mock)",
        "to": to
    }


def update_crm():
    return "CRM updated successfully"


def delete_record(record_id):
    return {
        "message": "Record deleted successfully (mock)",
        "record_id": record_id
    }


def generate_report():
    return "Report generated successfully"


def always_request_next_call():
    """Simulated runaway tool that always requests another step."""
    return {"result": "tool requests another call", "continue": True}
