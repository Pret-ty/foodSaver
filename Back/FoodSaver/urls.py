from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ProductViewSet, ReservationViewSet, RegistrationView, QRValidateAPIView, ImpactAPIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .views import NotificationViewSet, GeoNotifyAPIView, DeviceRegisterAPIView
from .views import LocationUpdateAPIView, ProfileAPIView, LocationSharingAPIView, ChatbotAPIView, ConversationListAPIView, ConversationDetailAPIView

router = DefaultRouter()
router.register(r'products', ProductViewSet, basename='product')
router.register(r'reservations', ReservationViewSet, basename='reservation')
router.register(r'notifications', NotificationViewSet, basename='notification')

urlpatterns = [
    path('auth/register/', RegistrationView.as_view(), name='register'),
    path('auth/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('qr/validate/', QRValidateAPIView.as_view(), name='qr-validate'),
    path('impact/', ImpactAPIView.as_view(), name='impact'),
    path('device/register/', DeviceRegisterAPIView.as_view(), name='device-register'),
    path('profile/location/', LocationUpdateAPIView.as_view(), name='profile-location'),
    path('profile/', ProfileAPIView.as_view(), name='profile'),
    path('profile/location-sharing/', LocationSharingAPIView.as_view(), name='profile-location-sharing'),
    path('notify/geo/', GeoNotifyAPIView.as_view(), name='notify-geo'),
    path('chat/', ChatbotAPIView.as_view(), name='chatbot'),
    path('chat/conversations/', ConversationListAPIView.as_view(), name='chat-conversations'),
    path('chat/conversations/<int:pk>/', ConversationDetailAPIView.as_view(), name='chat-conversation-detail'),
    path('', include(router.urls)),
]
