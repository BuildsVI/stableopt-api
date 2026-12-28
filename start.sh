#!/bin/bash
pip install flask numpy scipy requests --break-system-packages 2>/dev/null || pip install flask numpy scipy requests
python3 app.py
