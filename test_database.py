
from database import (
    create_tables,
    create_pending,
    get_pending,
    list_pending
)

# Create tables
create_tables()

print("Database created successfully!")

# Insert pending action
action_id = create_pending(
    "run-001",
    "send_email",
    {"to": "manager@x.com"},
    "call-001"
)

print("Pending action ID:", action_id)

# Get pending action
action = get_pending(action_id)

print("Pending action:", action)

# List pending actions
print("All pending actions:", list_pending())
