"""Load the test suite without provider credentials from the local environment."""
import os

for key in ("GROQ_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY", "PINECONE_API_KEY"):
    os.environ[key] = ""
