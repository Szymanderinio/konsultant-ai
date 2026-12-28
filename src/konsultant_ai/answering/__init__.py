"""Owns: the answer to a customer's question, from the passages of the search.

LiteLLM reads these when it is imported. Without them it loads `.env` into the environment and
downloads its price list.
"""

import os

os.environ["LITELLM_MODE"] = "PRODUCTION"
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
