with open('ui/app.js', 'r', encoding='utf-8') as f:
    text = f.read()

counts = {'{': 0, '}': 0, '(': 0, ')': 0, '[': 0, ']': 0}
in_str = None
escape = False
for i, ch in enumerate(text):
    if in_str:
        if escape:
            escape = False
        elif ch == '\\':
            escape = True
        elif ch == in_str:
            in_str = None
    else:
        if ch in ('"', "'", '`'):
            in_str = ch
        elif ch in counts:
            counts[ch] += 1

print('Brace counts:', counts)
assert counts['{'] == counts['}'], f"Mismatched braces: {counts['{']} vs {counts['}']}"
assert counts['('] == counts[')'], f"Mismatched parens: {counts['(']} vs {counts[')']}"
assert counts['['] == counts[']'], f"Mismatched brackets: {counts['[']} vs {counts[']']}"
print('Syntax balance OK!')
