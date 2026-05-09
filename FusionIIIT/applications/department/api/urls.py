from django.urls import re_path

from . import views

urlpatterns = [
    re_path(r"^dep-main/$", views.dep_api, name="dep_api"),
    re_path(r"^all-students/(?P<bid>[^/]+)/$", views.all_students_api, name="all_students_api"),
    re_path(r"^alumni-data/(?P<category>[^/]+)/(?P<branch>[^/]+)/$", views.alumni_data_api, name="alumni_data_api"),
    re_path(r"^information/$", views.information_api, name="information_api"),
    re_path(r"^information/update-create/$", views.information_update_create_api, name="information_update_create_api"),
    re_path(r"^hod-list/$", views.hod_list_api, name="hod_list_api"),
    re_path(r"^official-change-requests/$", views.official_change_requests_api, name="official_change_requests_api"),
    re_path(r"^official-change-requests/my/$", views.my_official_change_requests_api, name="my_official_change_requests_api"),
    re_path(
        r"^official-change-requests/(?P<request_id>[0-9]+)/decision/$",
        views.official_change_request_decision_api,
        name="official_change_request_decision_api",
    ),
    re_path(r"^labs/$", views.labs_api, name="labs_api"),
    re_path(r"^labsadd/$", views.labs_add_api, name="labs_add_api"),
    re_path(r"^labs/delete/$", views.labs_delete_api, name="labs_delete_api"),
    re_path(r"^facilities/$", views.facilities_api, name="facilities_api"),
    re_path(r"^facilities/delete/$", views.facilities_delete_api, name="facilities_delete_api"),
    re_path(r"^faculty-data/(?P<branch>[^/]+)/$", views.faculty_data_api, name="faculty_data_api"),
    re_path(r"^announcements/$", views.announcements_api, name="announcements_api"),
    re_path(r"^announcements/(?P<announcement_id>[0-9]+)/delete/$", views.announcement_delete_api, name="announcement_delete_api"),
    re_path(r"^announcements/(?P<announcement_id>[0-9]+)/hide/$", views.announcement_hide_api, name="announcement_hide_api"),
    re_path(r"^announcements/(?P<announcement_id>[0-9]+)/edit/$", views.announcement_edit_api, name="announcement_edit_api"),
    re_path(r"^ann-data/(?P<branch>[^/]+)/$", views.announcements_data_api, name="announcements_data_api"),
    re_path(r"^department-feedback/$", views.create_department_feedback, name="create_department_feedback"),
    re_path(r"^department-feedback-list/$", views.list_department_feedback, name="list_department_feedback"),
    re_path(r"^department-feedback/my/$", views.my_department_feedback, name="my_department_feedback"),
    re_path(
        r"^department-feedback/(?P<feedback_id>[0-9]+)/lifecycle/$",
        views.department_feedback_lifecycle_api,
        name="department_feedback_lifecycle_api",
    ),
    # Backward-compatible aliases used by older frontend builds.
    re_path(r"^feedback/create/$", views.create_department_feedback, name="create_department_feedback_legacy"),
    re_path(r"^feedback/$", views.list_department_feedback, name="list_department_feedback_legacy"),
    re_path(r"^stock-requests/$", views.stock_requests_api, name="stock_requests_api"),
    re_path(r"^stock-requests/(?P<request_id>[0-9]+)/approve/$", views.stock_request_approve, name="stock_request_approve"),
    re_path(r"^stock-requests/(?P<request_id>[0-9]+)/reject/$", views.stock_request_reject, name="stock_request_reject"),
    re_path(r"^stock-allocation/$", views.stock_allocation_api, name="stock_allocation_api"),
    re_path(r"^dept-details/$", views.department_details_api, name="department_details_api"),
    re_path(r"^system-notifications/$", views.send_system_notifications_api, name="send_system_notifications_api"),
]
