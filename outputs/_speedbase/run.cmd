@echo off
cd /d "C:\Users\ASUS\Desktop\construction monitoring"
"C:\Users\ASUS\Desktop\construction monitoring\.venv\Scripts\python.exe" -u scripts\pipeline.py --images sample_images --out outputs\_speedbase --device cpu --threads 8 1> "C:\Users\ASUS\Desktop\construction monitoring\outputs\_speedbase\stdout.log" 2> "C:\Users\ASUS\Desktop\construction monitoring\outputs\_speedbase\stderr.log"
