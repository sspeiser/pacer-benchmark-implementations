#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quick syntax check for progress.py """
import sys, os
sys.path.insert(0,"/localscratch/tmpdir.113285/task-1/tmp/pacer-agent-sandbox-ljarcmk9/pacer-django/courses") 
try:
    with open("./services/progress.py", "r") as f:
        code = f.read()  
    eval(code)  # Won't work directly since it has class structure, instead just syntax check    
    compile(open(f"./services/progress.py").read(), "./courses/services/__init__.py","exec") 
    print("Syntax OK - file compiles successfully to bytecode.") 
except SyntaxError as e:
    f.write(f"Syntax error at line {e.lineno}: {e.msg}\nCheck that lines ~1140-~750 where edits were made have proper indentation:\n{code[:83]}")  
except Exception as exc:
    