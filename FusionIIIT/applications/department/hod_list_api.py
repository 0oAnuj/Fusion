# New HOD List API Endpoint
# Add this function to FusionIIIT/applications/department/views.py

@csrf_exempt
def hod_list_api(request):
    """
    API endpoint to get list of all HODs with their contact information.
    Returns: [
        {
            "department": "CSE",
            "hod_name": "Dr. John Doe",
            "hod_email": "john@example.com",
            "hod_phone": "9876543210"
        }
    ]
    """
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        # Get all HOD designations and their current holders
        hod_designations = HoldsDesignation.objects.filter(
            designation__name__icontains="hod",
            working__isnull=False
        ).select_related("working", "designation").distinct()

        result = []

        for hod_record in hod_designations:
            hod_user = hod_record.working
            
            # Get user's extra info for phone and department
            extra_info = ExtraInfo.objects.filter(user=hod_user).select_related("department").first()
            
            if not extra_info or not extra_info.department:
                continue
            
            # Build HOD name
            name_parts = [extra_info.title] if extra_info.title else []
            if hod_user.first_name:
                name_parts.append(hod_user.first_name)
            if hod_user.last_name:
                name_parts.append(hod_user.last_name)
            
            hod_name = " ".join(name_parts) if name_parts else hod_user.username
            
            # Get phone number
            phone_no = str(extra_info.phone_no) if extra_info.phone_no and extra_info.phone_no != 9999999999 else "NA"
            
            # Get email
            email = hod_user.email if hod_user.email else "NA"
            
            # Get department name
            department_name = extra_info.department.name if extra_info.department.name else "NA"
            
            result.append({
                "department": department_name,
                "hod_name": hod_name,
                "hod_email": email,
                "hod_phone": phone_no
            })

        # Sort by department name
        result.sort(key=lambda x: x["department"])
        
        return JsonResponse(result, safe=False)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)
