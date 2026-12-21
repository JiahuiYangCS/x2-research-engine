"""Guest entry point for X2 Research Engine C."""
import os

os.environ["X2_STREAMLIT_LIVE_ONLY"] = "1"
from x2_research.web import main

main()
