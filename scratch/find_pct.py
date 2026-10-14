import re
import sys
sys.stdout.reconfigure(encoding='utf-8')

with open("ui/app.js", "r", encoding="utf-8") as f:
    for idx, line in enumerate(f, 1):
        if "%" in line:
            # check if line contains text with %
            m = re.findall(r"([^\s;:{}\(\)\'\",`]*%[^\s;:{}\(\)\'\",`]*)", line)
            # filter out css units like 100%, 0%, 50%
            filtered = [x for x in m if not re.match(r"^\d+(?:\.\d+)?%$", x)]
            if filtered:
                print(f"{idx}: {line.strip()[:110]}")
