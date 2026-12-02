from pathlib import Path

p = Path(__file__).resolve().parents[2] / "frontend" / "src" / "views" / "Documents.vue"
text = p.read_text(encoding="utf-8")
bad = "throw Object __paused: true }"
print("bad_count_before", text.count(bad))
text = text.replace(bad, "throw pausedError()")

needle = "const INTERRUPT_KEY = 'kb_upload_interrupt'\n"
helper = (
    "const INTERRUPT_KEY = 'kb_upload_interrupt'\n"
    "\n"
    "function pausedError() {\n"
    "  return Object.assign(new Error('paused'), { __paused: true })\n"
    "}\n"
)
if needle in text and "function pausedError()" not in text:
    text = text.replace(needle, helper, 1)

p.write_text(text, encoding="utf-8")
for i, line in enumerate(text.splitlines(), 1):
    if "throw" in line and "paused" in line:
        print(f"{i}:{line}")
print("ok")
