from django.urls import include, re_path
from . import views

app_name = 'dep'

urlpatterns = [

    re_path(r'^$', views.dep_main, name='dep'),
    re_path(r'^facView/$', views.faculty_view, name='faculty_view'),
    re_path(r'^staffView/$', views.staff_view, name='staff_view'),
    re_path(r'^All_Students/(?P<bid>[0-9]+)/$', views.all_students, name='all_students'),
    re_path(r'^approved/$', views.approved, name='approved'),
    re_path(r'^deny/$', views.deny, name='deny'),

    re_path(r'^api/', include('applications.department.api.urls')),
]