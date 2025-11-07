from django.shortcuts import get_object_or_404
from rest_framework import viewsets, status, permissions, serializers
from drf_spectacular.utils import extend_schema, OpenApiExample
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView
from django.contrib.auth.models import User
from .models import Profile, Product, Reservation, DonationRecord, Notification, Conversation
from .serializers import (
	UserRegistrationSerializer,
	ProductSerializer,
	ReservationSerializer,
	ReservationCreateSerializer,
	NotificationSerializer,
	DonationRecordSerializer,
	SimpleMessageSerializer,
	ImpactSerializer,
	GeoNotifyResponseSerializer,
	RegistrationResponseSerializer,
	LocationSerializer,
	ProfileUpdateSerializer,
	LocationSharingSerializer,
	ProfileSerializer,
	ConversationSerializer,
)
from rest_framework_simplejwt.views import TokenObtainPairView
import qrcode
import io
import base64
from django.utils import timezone
from django.db.models import Sum
from rest_framework.throttling import SimpleRateThrottle
from .utils import send_push
import math


class IsAdminProfile(permissions.BasePermission):
	def has_permission(self, request, view):
		return request.user.is_authenticated and (request.user.is_staff or (getattr(request.user, 'profile', None) and request.user.profile.role == 'admin'))


class IsDonorOrAdmin(permissions.BasePermission):
	def has_permission(self, request, view):
		# allow either donors or admin-role users
		donor_ok = getattr(request.user, 'profile', None) and request.user.profile.role == 'donor'
		admin_ok = request.user.is_staff or (getattr(request.user, 'profile', None) and request.user.profile.role == 'admin')
		return request.user.is_authenticated and (donor_ok or admin_ok)


class RegistrationView(APIView):
	permission_classes = [permissions.AllowAny]

	@extend_schema(
		request=UserRegistrationSerializer,
		responses={201: RegistrationResponseSerializer},
		examples=[
			OpenApiExample(
				'Register example',
				summary='Create a beneficiary account',
				value={
					'username': 'alice',
					'email': 'alice@example.com',
					'password': 'secret123',
					'role': 'beneficiary',
					'phone': '+22966123456'
				},
				media_type='application/json'
			)
		],
		tags=['Auth']
	)
	def post(self, request):
		serializer = UserRegistrationSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)
		user = serializer.save()
		return Response({'id': user.id, 'username': user.username}, status=status.HTTP_201_CREATED)


class IsDonor(permissions.BasePermission):
	def has_permission(self, request, view):
		return request.user.is_authenticated and getattr(request.user, 'profile', None) and request.user.profile.role == 'donor'


class IsBeneficiary(permissions.BasePermission):
	def has_permission(self, request, view):
		return request.user.is_authenticated and getattr(request.user, 'profile', None) and request.user.profile.role == 'beneficiary'


@extend_schema(tags=['Products'])
class ProductViewSet(viewsets.ModelViewSet):
	queryset = Product.objects.all().order_by('-created_at')
	serializer_class = ProductSerializer

	def get_permissions(self):
		if self.action in ('create', 'update', 'partial_update', 'destroy'):
			return [permissions.IsAuthenticated(), IsDonor()]
		return [permissions.AllowAny()]

	def perform_create(self, serializer):
		serializer.save(donor=self.request.user)


@extend_schema(tags=['Reservations'])
class ReservationViewSet(viewsets.ModelViewSet):
	queryset = Reservation.objects.all().order_by('-reserved_at')
	serializer_class = ReservationSerializer

	# throttle reservations specifically
	class ReservationRateThrottle(SimpleRateThrottle):
		scope = 'reservations'

		def get_cache_key(self, request, view):
			# Use user id for authenticated users, otherwise use client IP
			if getattr(request, 'user', None) and request.user.is_authenticated:
				return f"{self.scope}-user-{request.user.pk}"
			# fallback to IP-based key
			ident = self.get_ident(request)
			return f"{self.scope}-anon-{ident}"

	throttle_classes = [ReservationRateThrottle]

	def get_permissions(self):
		if self.action in ('create',):
			return [permissions.IsAuthenticated(), IsBeneficiary()]
		return [permissions.IsAuthenticated()]

	def get_serializer_class(self):
		if self.action == 'create':
			return ReservationCreateSerializer
		return ReservationSerializer

	@extend_schema(
		request=ReservationCreateSerializer,
		responses={201: ReservationSerializer},
		examples=[
			OpenApiExample(
				'Reserve example',
				summary='Reserve 2 kg of a product',
				value={'product': 1, 'quantity': 2.0},
				media_type='application/json'
			)
		],
	)
	def create(self, request, *args, **kwargs):
		serializer = ReservationCreateSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)
		product = serializer.validated_data['product']
		quantity = serializer.validated_data['quantity']
		# simple checks
		if not product.is_available:
			return Response({'detail': 'Product not available'}, status=status.HTTP_400_BAD_REQUEST)
		if quantity > product.quantity:
			return Response({'detail': 'Requested quantity exceeds available quantity'}, status=status.HTTP_400_BAD_REQUEST)

		reservation = Reservation.objects.create(product=product, beneficiary=request.user, quantity=quantity, status='reserved')

		# generate QR code image (encode reservation id and token)
		payload = f"reservation:{reservation.id};token:{reservation.qr_token}"
		img = qrcode.make(payload)
		buffer = io.BytesIO()
		# notify beneficiary and donor
		try:
			send_push(reservation.beneficiary, f'Your reservation {reservation.id} has been picked up')
		except Exception:
			pass
		try:
			send_push(reservation.product.donor, f'Reservation {reservation.id} was picked up')
		except Exception:
			pass
		img.save(buffer, format='PNG')
		img_b64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
		qr_data_uri = f"data:image/png;base64,{img_b64}"

		response_data = ReservationSerializer(reservation).data
		response_data['qr_image'] = qr_data_uri
		return Response(response_data, status=status.HTTP_201_CREATED)


class QRValidateAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(
		request=serializers.DictField(child=serializers.CharField()),
		responses={200: SimpleMessageSerializer},
		examples=[
			OpenApiExample(
				'QR validate example',
				summary='Validate a reservation pickup using reservation id and token',
				value={'reservation_id': 1, 'token': '550e8400-e29b-41d4-a716-446655440000'},
				media_type='application/json'
			)
		],
		tags=['Pickups']
	)
	def post(self, request):
		"""Validate QR code at pickup. Expect reservation id and token in body or in QR payload."""
		reservation_id = request.data.get('reservation_id')
		token = request.data.get('token')
		if not reservation_id or not token:
			return Response({'detail': 'reservation_id and token required'}, status=status.HTTP_400_BAD_REQUEST)

		reservation = get_object_or_404(Reservation, id=reservation_id)
		if str(reservation.qr_token) != str(token):
			return Response({'detail': 'Invalid token'}, status=status.HTTP_400_BAD_REQUEST)
		if reservation.qr_used:
			return Response({'detail': 'QR already used'}, status=status.HTTP_400_BAD_REQUEST)

		# mark picked up
		reservation.qr_used = True
		reservation.status = 'picked_up'
		reservation.pickup_validated_at = timezone.now()
		reservation.save()

		# decrement product quantity
		product = reservation.product
		product.quantity = max(0, product.quantity - reservation.quantity)
		if product.quantity <= 0:
			product.is_available = False
		product.save()

		# create donation record
		DonationRecord.objects.create(reservation=reservation, weight_saved=reservation.quantity)

		return Response({'detail': 'Pickup validated'}, status=status.HTTP_200_OK)


class ImpactAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(
		responses={200: ImpactSerializer},
		examples=[OpenApiExample('Impact example', value={'personal_saved': 5.0, 'collective_saved': 123.4})],
		tags=['Impact']
	)
	def get(self, request):
		# personal stats
		personal_saved = DonationRecord.objects.filter(reservation__beneficiary=request.user).aggregate(total=Sum('weight_saved'))['total'] or 0
		# collective stats
		collective_saved = DonationRecord.objects.aggregate(total=Sum('weight_saved'))['total'] or 0
		return Response({'personal_saved': personal_saved, 'collective_saved': collective_saved})


@extend_schema(tags=['Notifications'])
class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
	"""Users can list their notifications. Creation is done via geolocation endpoint or admin tools."""
	queryset = Notification.objects.all().order_by('-created_at')
	serializer_class = NotificationSerializer

	def get_queryset(self):
		return Notification.objects.filter(user=self.request.user).order_by('-created_at')


class DeviceTokenSerializer(serializers.Serializer):
	push_token = serializers.CharField(max_length=512)
	platform = serializers.ChoiceField(choices=(('android', 'android'), ('ios', 'ios')), required=False)


class DeviceRegisterAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(
		request=DeviceTokenSerializer,
		responses={200: SimpleMessageSerializer},
		examples=[OpenApiExample('Device example', value={'push_token': '<fcm_token>', 'platform': 'android'}, media_type='application/json')],
		tags=['Devices']
	)
	def post(self, request):
		serializer = DeviceTokenSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)
		token = serializer.validated_data['push_token']
		profile = getattr(request.user, 'profile', None)
		if not profile:
			return Response({'detail': 'Profile not found'}, status=status.HTTP_400_BAD_REQUEST)
		profile.push_token = token
		profile.save()
		return Response({'detail': 'Device token saved'})


class LocationUpdateAPIView(APIView):
	"""Allow authenticated users to POST their current location (latitude/longitude) to update their Profile."""
	permission_classes = [permissions.IsAuthenticated]
	# throttle frequent location updates
	class LocationRateThrottle(SimpleRateThrottle):
		scope = 'location'

		def get_cache_key(self, request, view):
			if getattr(request, 'user', None) and request.user.is_authenticated:
				return f"{self.scope}-user-{request.user.pk}"
			ident = self.get_ident(request)
			return f"{self.scope}-anon-{ident}"

	throttle_classes = [LocationRateThrottle]

	@extend_schema(
		request=LocationSerializer,
		responses={200: SimpleMessageSerializer},
		examples=[OpenApiExample('Location example', value={'latitude': 6.3703, 'longitude': 2.3912}, media_type='application/json')],
		tags=['Profile']
	)
	def post(self, request):
		serializer = LocationSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)
		lat = serializer.validated_data['latitude']
		lon = serializer.validated_data['longitude']
		profile = getattr(request.user, 'profile', None)
		if not profile:
			return Response({'detail': 'Profile not found'}, status=status.HTTP_400_BAD_REQUEST)
		# respect user's location sharing preference
		if not getattr(profile, 'location_sharing', True):
			return Response({'detail': 'Location sharing is disabled by user'}, status=status.HTTP_403_FORBIDDEN)
		profile.latitude = lat
		profile.longitude = lon
		profile.save()
		return Response({'detail': 'Location updated'})


class ProfileAPIView(APIView):
	"""GET to retrieve current profile, PATCH to update allowed fields (phone only)."""
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(request=ProfileUpdateSerializer, responses={200: ProfileSerializer}, tags=['Profile'])
	def patch(self, request):
		serializer = ProfileUpdateSerializer(data=request.data, partial=True)
		serializer.is_valid(raise_exception=True)
		profile = getattr(request.user, 'profile', None)
		if not profile:
			return Response({'detail': 'Profile not found'}, status=status.HTTP_400_BAD_REQUEST)
		phone = serializer.validated_data.get('phone')
		if phone is not None:
			profile.phone = phone
		profile.save()
		# return the updated profile so the response matches the declared schema and is useful to the client
		return Response(ProfileSerializer(profile).data)

	@extend_schema(responses={200: ProfileSerializer}, tags=['Profile'])
	def get(self, request):
		profile = getattr(request.user, 'profile', None)
		if not profile:
			return Response({'detail': 'Profile not found'}, status=status.HTTP_400_BAD_REQUEST)
		return Response(ProfileSerializer(profile).data)


class LocationSharingAPIView(APIView):
	"""Enable or disable location sharing for the authenticated user."""
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(request=LocationSharingSerializer, responses={200: SimpleMessageSerializer}, tags=['Profile'])
	def post(self, request):
		serializer = LocationSharingSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)
		enabled = serializer.validated_data['enabled']
		profile = getattr(request.user, 'profile', None)
		if not profile:
			return Response({'detail': 'Profile not found'}, status=status.HTTP_400_BAD_REQUEST)
		profile.location_sharing = enabled
		profile.save()


class ChatbotAPIView(APIView):
	"""Simple chatbot endpoint.

	POST /api/chat/ with {conversation_id?, message, language?}
	Stores messages and returns an assistant reply. Replies are generated by `generate_chat_response` in `utils.py`.
	"""
	permission_classes = [permissions.AllowAny]

	@extend_schema(request=__import__('FoodSaver.serializers', fromlist=['ChatRequestSerializer']).ChatRequestSerializer,
				   responses={200: __import__('FoodSaver.serializers', fromlist=['ChatResponseSerializer']).ChatResponseSerializer},
				   tags=['Chatbot'])
	def post(self, request):
		ChatReq = __import__('FoodSaver.serializers', fromlist=['ChatRequestSerializer']).ChatRequestSerializer
		serializer = ChatReq(data=request.data)
		serializer.is_valid(raise_exception=True)
		data = serializer.validated_data
		conv_id = data.get('conversation_id')
		message_text = data.get('message')
		language = data.get('language')

		# find or create conversation
		Conversation = __import__('FoodSaver.models', fromlist=['Conversation']).Conversation
		ChatMessage = __import__('FoodSaver.models', fromlist=['ChatMessage']).ChatMessage
		conv = None
		if conv_id:
			try:
				conv = Conversation.objects.get(id=conv_id)
			except Conversation.DoesNotExist:
				return Response({'detail': 'Conversation not found'}, status=status.HTTP_404_NOT_FOUND)
		else:
			user = request.user if getattr(request, 'user', None) and request.user.is_authenticated else None
			conv = Conversation.objects.create(user=user, language=language)

		# store user message
		user_obj = request.user if getattr(request, 'user', None) and request.user.is_authenticated else None
		ChatMessage.objects.create(conversation=conv, sender='user', text=message_text, language=language)

		# generate reply
		from .utils import generate_chat_response
		reply_text, provider, provider_raw = generate_chat_response(user_obj, message_text, language=language, conversation=conv)

		# store bot message
		bot_msg = ChatMessage.objects.create(conversation=conv, sender='bot', text=reply_text, language=language, provider=provider, provider_response=provider_raw)

		resp = {
			'conversation_id': conv.id,
			'reply': reply_text,
			'language': language,
		}
		return Response(resp)


class ConversationListAPIView(APIView):
	"""List conversations for the authenticated user."""
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(responses={200: ConversationSerializer(many=True)}, tags=['Chatbot'])
	def get(self, request):
		Conversation = __import__('FoodSaver.models', fromlist=['Conversation']).Conversation
		qs = Conversation.objects.filter(user=request.user).order_by('-updated_at')
		return Response(ConversationSerializer(qs, many=True).data)


class ConversationDetailAPIView(APIView):
	"""Retrieve a single conversation (including messages) for the authenticated user."""
	permission_classes = [permissions.IsAuthenticated]

	@extend_schema(responses={200: ConversationSerializer}, tags=['Chatbot'])
	def get(self, request, pk):
		Conversation = __import__('FoodSaver.models', fromlist=['Conversation']).Conversation
		try:
			conv = Conversation.objects.get(id=pk)
		except Conversation.DoesNotExist:
			return Response({'detail': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
		if conv.user != request.user:
			return Response({'detail': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
		return Response(ConversationSerializer(conv).data)
		return Response({'detail': 'Location sharing ' + ('enabled' if enabled else 'disabled')})


class GeoNotifyAPIView(APIView):
	"""Send notifications to users within a radius (km) of a lat/lon.

	Body: { "latitude": float, "longitude": float, "radius_km": float, "message": str }
	"""
	permission_classes = [permissions.IsAuthenticated, IsDonorOrAdmin]
	def haversine_km(self, lat1, lon1, lat2, lon2):
		# returns distance in kilometers between two lat/lon
		R = 6371.0
		phi1 = math.radians(lat1)
		phi2 = math.radians(lat2)
		dphi = math.radians(lat2 - lat1)
		dlambda = math.radians(lon2 - lon1)
		a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
		c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
		return R * c

	@extend_schema(
		request=serializers.DictField(),
		responses={200: GeoNotifyResponseSerializer},
		examples=[OpenApiExample('Geo notify example', value={
			'latitude': 6.3703,
			'longitude': 2.3912,
			'radius_km': 5,
			'message': '5kg of bread available at Supermarché du Pont'
		}, media_type='application/json')],
		tags=['Notifications']
	)
	def post(self, request):
		data = request.data
		try:
			lat = float(data.get('latitude'))
			lon = float(data.get('longitude'))
			radius_km = float(data.get('radius_km', 5.0))
			message = str(data.get('message', ''))
		except (TypeError, ValueError):
			return Response({'detail': 'Invalid lat/lon/radius'}, status=status.HTTP_400_BAD_REQUEST)

		if not message:
			return Response({'detail': 'message is required'}, status=status.HTTP_400_BAD_REQUEST)

		# find candidate users with profile coordinates
		recipients = []
		profiles = Profile.objects.exclude(latitude__isnull=True).exclude(longitude__isnull=True)
		for p in profiles:
			try:
				dist = self.haversine_km(lat, lon, p.latitude, p.longitude)
			except Exception:
				continue
			if dist <= radius_km:
				recipients.append(p.user)

		created = 0
		for u in recipients:
			Notification.objects.create(user=u, message=message)
			try:
				send_push(u, message)
			except Exception:
				pass
			created += 1

		return Response({'notified': created, 'recipients': [u.id for u in recipients]})

