"""Shared fixtures for the Lucky Cookie regression suite."""

import logging
import os
from pathlib import Path

import pytest

# Silence Streamlit bare-mode warnings; tests never need a browser
logging.disable(logging.WARNING)

REPO_ROOT = Path(__file__).resolve().parent.parent

# app.py and the loaders use repo-relative template paths
os.chdir(REPO_ROOT)

from modules.trial_balance import load_wtb_master  # noqa: E402


@pytest.fixture(scope="session")
def wtb_master():
    """The shipped WTB Master, loaded once per test session."""
    return load_wtb_master()


@pytest.fixture(scope="session")
def app_module():
    """Import app.py once (executes the Streamlit script in bare mode)."""
    import app

    return app
