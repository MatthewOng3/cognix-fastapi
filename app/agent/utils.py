import sys
import os


def load_prompt(prompt_path: str) -> str:
    """@Description:
    Load prompt stored in a txt file
    """
    # if sys.argv and sys.argv[0] and "uvicorn" in sys.argv[0]:
    #     prompt_path = f"app/{prompt_path}"
    # with open(prompt_path, encoding="utf-8") as f:
    #     return f.read()
    # app/agent/utils.py
    
    #THIS BASICALLY MEANS it gets up until agent directory, so prompt no need agfent prefix
    base_path = os.path.dirname(__file__)  # directory of utils.py
    full_path = os.path.join(base_path, prompt_path)
    with open(full_path, encoding="utf-8") as f:
        return f.read()

def format_presets(presets: dict) -> str:
    return "\n".join([f"- **{k}**: {v}" for k, v in presets.items()])