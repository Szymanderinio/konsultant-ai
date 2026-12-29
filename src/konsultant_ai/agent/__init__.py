"""Owns: a conversation with a customer, from the message to the claim or the hand-off (M5).

The model chooses the next step; code guards the claim, the hand-off and what a consultant gets
(decision 0020). LangGraph reads this when it is imported: without it the library builds any Python
type that it finds in a saved conversation.
"""

import os

os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
