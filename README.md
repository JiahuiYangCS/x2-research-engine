# X2 Research Engine C

Entry point `app.py`. Use Python 3.12 and `requirements.txt`.

Configure site credentials in Streamlit Secrets. For search, provide TAVILY_API_KEY or EXA_API_KEY, plus DEEPSEEK_API_KEY or GEMINI_API_KEY. Leave X2_DEALER_ARCHIVE_REPO, X2_DEALER_ARCHIVE_SSH_KEY and X2_STREAMLIT_GPT_COMPARE unset to keep sessions separate and avoid offering site-funded GPT comparisons.

Append `?mode=search` to open the search view. Check code version, session separation, usage limits and sharing settings before releasing the URL.
