from __future__ import annotations

import runpy
import subprocess
import sys
import tempfile

import streamlit as st

REPOSITORY = "https://github.com/d-q222/phr_app"
LAST_VERSION = "streamlit-final"


@st.cache_resource(show_spinner=False)
def last_version() -> str:
    folder = tempfile.mkdtemp(prefix="phr-streamlit-")
    subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--depth=1", "--branch", LAST_VERSION, REPOSITORY, folder], check=True, timeout=60)
    sys.path.insert(0, folder)
    return folder


runpy.run_path(f"{last_version()}/app.py", run_name="__main__")
