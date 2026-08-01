#!/usr/bin/env python
"""Script to apply enrollment access control restrictions."""

import re

# Read instructor router source code 
file_path = "app/routers/instructor.py"
with open(file_path, "r") as f:
    content = f.read()

print("Reading file... Success!")
