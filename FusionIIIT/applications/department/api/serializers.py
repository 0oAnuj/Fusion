from rest_framework import serializers


class StockRequestCreateSerializer(serializers.Serializer):
    itemName = serializers.CharField(max_length=200)
    quantity = serializers.IntegerField(min_value=1)
    department = serializers.CharField(max_length=40)
    description = serializers.CharField(required=False, allow_blank=True)


class StockAllocationSerializer(serializers.Serializer):
    requestId = serializers.IntegerField(required=False)
    item = serializers.CharField(max_length=200, required=False, allow_blank=True)
    quantity = serializers.IntegerField(min_value=1, required=False)
    department = serializers.CharField(max_length=40, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
