import re
import sys
import glob
sys.stdout.reconfigure(encoding='utf-8')

for fpath in glob.glob("ui/*.html"):
    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
        for idx, line in enumerate(f, 1):
            s = line.strip()
            if "%" in s:
                rem = re.sub(r'style=[\'"][^"\']*[\'"]', '', s)
                if "%" in rem:
                    print(f"{fpath}:{idx}: {rem[:100]}")

with open("ui/app.js", "r", encoding="utf-8") as f:
    lines = f.readlines()

for idx, line in enumerate(lines, 1):
    if "%" in line:
        stripped = line.strip()
        # Exclude purely CSS style assignments like: elem.style.width = ... + "%"
        # and modulo operations like % 2, % 100, % CHRONO_PALETTE.length
        # and regex/comments
        is_css_style = bool(re.search(r'\.style\.(?:width|height|left|top|bottom|right)\s*=', stripped))
        is_modulo = bool(re.search(r'[a-zA-Z0-9_\)]\s*%\s*[a-zA-Z0-9_\(]', stripped))
        is_inline_style = bool(re.search(r'style=[\'"][^"\'>]*(?:width|height|left|top|bottom|right):[^"\'>]*%[^\'">]*[\'"]', stripped))
        
        # If it's modulo or pure CSS style assignment
        if is_css_style or is_inline_style:
            # Check if there is also non-CSS % in the same line
            # Remove style="..." and .style.width = ...
            rem = re.sub(r'style=[\'"][^"\'>]*[\'"]', '', stripped)
            rem = re.sub(r'\.style\.[a-zA-Z]+\s*=[^;]+;', '', rem)
            if "%" not in rem:
                continue
        elif is_modulo:
            # Check if there's a % that isn't modulo
            rem = re.sub(r'[a-zA-Z0-9_\)]\s*%\s*[a-zA-Z0-9_\(]', '', stripped)
            if "%" not in rem:
                continue
                
        print(f"Line {idx}: {stripped}")
