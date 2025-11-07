from django.contrib.auth.models import User
from rest_framework import serializers
from django.utils import timezone
from .models import Profile, Product, Reservation, Notification, DonationRecord
from rest_framework import serializers as drf_serializers


class UserRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)
    role = serializers.ChoiceField(source='profile.role', choices=Profile._meta.get_field('role').choices, write_only=True, required=False)
    phone = serializers.CharField(source='profile.phone', required=False, allow_blank=True)

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'password', 'role', 'phone')

    def create(self, validated_data):
        profile_data = validated_data.pop('profile', {})
        password = validated_data.pop('password')
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        # set profile
        role = profile_data.get('role')
        phone = profile_data.get('phone')
        if hasattr(user, 'profile'):
            if role:
                user.profile.role = role
            if phone:
                user.profile.phone = phone
            user.profile.save()
        return user


class ProfileSerializer(serializers.ModelSerializer):
    user = serializers.StringRelatedField()

    class Meta:
        model = Profile
        fields = ('user', 'role', 'phone', 'latitude', 'longitude', 'created_at')


class ProductSerializer(serializers.ModelSerializer):
    donor = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = Product
        fields = ('id', 'donor', 'title', 'description', 'category', 'quantity', 'unit', 'photo', 'expires_at', 'created_at', 'is_available')

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Quantity must be positive')
        return value

    def validate_photo(self, value):
        # validate image size and type
        if not value:
            return value
        max_mb = getattr(__import__('django.conf').conf.settings, 'MAX_UPLOAD_SIZE_MB', 5)
        if value.size > max_mb * 1024 * 1024:
            raise drf_serializers.ValidationError(f'Image too large (max {max_mb} MB)')
        content_type = getattr(value, 'content_type', '')
        allowed = ('image/jpeg', 'image/png', 'image/jpg')
        if content_type and content_type.lower() not in allowed:
            raise drf_serializers.ValidationError('Unsupported image type')
        return value


class ReservationSerializer(serializers.ModelSerializer):
    beneficiary = serializers.StringRelatedField(read_only=True)
    product = ProductSerializer(read_only=True)

    class Meta:
        model = Reservation
        fields = ('id', 'product', 'beneficiary', 'quantity', 'status', 'reserved_at', 'pickup_validated_at', 'qr_token', 'qr_used')


class ReservationCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reservation
        fields = ('product', 'quantity')

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Reserved quantity must be positive')
        return value

    def validate(self, attrs):
        product = attrs.get('product')
        qty = attrs.get('quantity')
        if not product.is_available:
            raise serializers.ValidationError('Product is not available')
        if product.expires_at and product.expires_at < timezone.now():
            raise serializers.ValidationError('Product has expired')
        if qty > product.quantity:
            raise serializers.ValidationError('Requested quantity exceeds available quantity')
        return attrs


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ('id', 'user', 'message', 'created_at', 'is_read')


class DonationRecordSerializer(serializers.ModelSerializer):
    reservation = ReservationSerializer(read_only=True)

    class Meta:
        model = DonationRecord
        fields = ('id', 'reservation', 'weight_saved', 'recorded_at')


class SimpleMessageSerializer(serializers.Serializer):
    detail = serializers.CharField()


class ImpactSerializer(serializers.Serializer):
    personal_saved = serializers.FloatField()
    collective_saved = serializers.FloatField()


class GeoNotifyResponseSerializer(serializers.Serializer):
    notified = serializers.IntegerField()
    recipients = serializers.ListField(child=serializers.IntegerField())


class RegistrationResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()


class LocationSerializer(serializers.Serializer):
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()

    def validate_latitude(self, value):
        if value < -90 or value > 90:
            raise serializers.ValidationError('Latitude must be between -90 and 90')
        return value

    def validate_longitude(self, value):
        if value < -180 or value > 180:
            raise serializers.ValidationError('Longitude must be between -180 and 180')
        return value


class ProfileUpdateSerializer(serializers.Serializer):
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class LocationSharingSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class ChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = __import__('FoodSaver.models', fromlist=['ChatMessage']).ChatMessage
        fields = ('id', 'sender', 'text', 'language', 'provider', 'provider_response', 'created_at')


class ConversationSerializer(serializers.ModelSerializer):
    messages = ChatMessageSerializer(many=True, read_only=True)

    class Meta:
        model = __import__('FoodSaver.models', fromlist=['Conversation']).Conversation
        fields = ('id', 'user', 'title', 'language', 'created_at', 'updated_at', 'messages')


class ChatRequestSerializer(serializers.Serializer):
    conversation_id = serializers.IntegerField(required=False)
    message = serializers.CharField()
    language = serializers.CharField(required=False, allow_blank=True)


class ChatResponseSerializer(serializers.Serializer):
    conversation_id = serializers.IntegerField()
    reply = serializers.CharField()
    language = serializers.CharField(required=False)
