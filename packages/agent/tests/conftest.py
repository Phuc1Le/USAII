"""Automated tests use fake credentials; live checks are separate scripts."""
import os

os.environ['GEMINI_API_KEY'] = 'test-gemini-key'
os.environ['SERP_API_KEY'] = 'test-serp-key'

import pydantic_ai.models

pydantic_ai.models.ALLOW_MODEL_REQUESTS = False
