"""The Shared Specialist Contract (prompt 3.3) and how it joins each specialist's own prompt."""
from pathlib import Path

CONTRACT = (Path(__file__).parent / "contract.txt").read_text()


def compose(own_prompt: str) -> str:
    """System prompt for a specialist: its own prompt, then the contract. Neither is edited."""
    return own_prompt.rstrip("\n") + "\n\n" + CONTRACT.rstrip("\n") + "\n"
