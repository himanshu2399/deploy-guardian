"""
Shared fixtures for rollout controller tests.
"""

import os
import sys

# Add the parent directory so we can import from the service module
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
