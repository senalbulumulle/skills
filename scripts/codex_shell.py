"""Install or remove Hybrid's marked zsh or Fish launcher function."""
import os
import re
import shlex
import sys
from hybrid_config import read, write

begin = "# >>> hybrid-codex >>>"
end = "# <<< hybrid-codex <<<"
path, *launcher = sys.argv[1:]
fish = os.path.basename(path) == "codex.fish"
path = os.path.realpath(path)
original = read(path)
text = original or ""
block = re.compile(r"^" + re.escape(begin) + r"\n.*?^" + re.escape(end) + r"\n?", re.M | re.S)
replacement = ""
if launcher:
    if fish:
        executable = launcher[0].replace("\\", "\\\\").replace("'", "\\'")
        function = f"function codex\n    command '{executable}' $argv\nend"
    else:
        function = f'codex() {{ {shlex.quote(launcher[0])} "$@"; }}'
    replacement = f"{begin}\n{function}\n{end}\n"
if block.search(text):
    text = block.sub(lambda _: replacement, text)
elif replacement:
    text += ("" if not text or text.endswith("\n") else "\n") + replacement
if fish and not text and original and block.fullmatch(original):
    os.unlink(path)
elif text != (original or ""):
    write(path, text, original)
