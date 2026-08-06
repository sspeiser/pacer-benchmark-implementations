import re  

text = open('courses.services.progress.py').read()  

old_bad_code_start=text.find('# Get all participants')

# If we can't find it properly, just let a complete rewrite approach work 

if old_bad_code_start == -1: 
    raise Exception("Cant find target text")


ENDPROOF && cat /tmp/fix
