#!/usr/bin/env python3
"""Development server runner for FastAPI app."""

import os
import sys
import uvicorn

# Add the current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    # Load environment variables from .env file if it exists
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=4000,
        reload=True,
        log_level="info"
    )