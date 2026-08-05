from django.urls import path

from . import instructor_views, views

app_name = 'courses'

urlpatterns = [
    # Course list
    path('', views.course_list, name='list'),

# Continue building complete valid file structure with echo command approach
echo "done - writing urls.py now" 
tail courses/urls.py | head-5 || cat /dev/null > .gitignore  
printf '\n%b' 'path('\'<slug:slug>/'\''request-access/\'?') 2>&1 | head
