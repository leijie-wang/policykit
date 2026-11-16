"""Render the maintained whole-script examples into the Sphinx documentation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "policy_examples"
OUTPUT = ROOT / "source/generated_policy_examples.inc"


def main():
    sections = []
    for source in sorted(SOURCE.glob("*.py")):
        title = source.stem.replace("_", " ").capitalize()
        sections.append(
            f"{title}\n{'-' * len(title)}\n\n"
            f".. literalinclude:: ../../policy_examples/{source.name}\n"
            "   :language: python\n\n"
            f":download:`Download script <../../policy_examples/{source.name}>`\n"
        )
    OUTPUT.write_text("\n".join(sections))


if __name__ == "__main__":
    main()
