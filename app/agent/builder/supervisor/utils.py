import re

from app.agent.utils import load_prompt


def build_tsc_fix_prompt(tsc_errors: str, original_query: str) -> str:
    """
    Build a focused fix prompt from TypeScript compiler errors.
    Loads template from app/agent/builder/supervisor/tsc_fix_prompt.txt
    """
    # Parse affected file paths from tsc output
    # tsc error format: src/components/Foo.tsx(12,5): error TS2345: ...
    file_pattern = re.compile(r'^(src/[^\s(]+)\(\d+,\d+\)')
    affected_files = list(dict.fromkeys(
        m.group(1)
        for line in tsc_errors.splitlines()
        if (m := file_pattern.match(line.strip()))
    ))

    files_section = ""
    if affected_files:
        files_list = "\n".join(f"- {f}" for f in affected_files)
        files_section = f"AFFECTED FILES (read these before making any changes):\n{files_list}"

    template = load_prompt("builder/supervisor/tsc_fix_prompt.txt")
    
    return template.format(
        original_query=original_query,
        files_section=files_section,
        tsc_errors=tsc_errors,
    )