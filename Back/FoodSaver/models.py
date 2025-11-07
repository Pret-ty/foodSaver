from django.conf import settings
from django.db import models
from django.contrib.auth.models import User
import uuid
from django.db.models.signals import post_save
from django.dispatch import receiver


# Role choices
ROLE_CHOICES = (
	('donor', 'Donor'),
	('beneficiary', 'Beneficiary'),
	('admin', 'Administrator'),
)


class Profile(models.Model):
	user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
	role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='beneficiary')
	phone = models.CharField(max_length=32, blank=True, null=True)
	# push token for mobile push notifications (optional)
	push_token = models.CharField(max_length=512, blank=True, null=True)

	# Whether user consents to share location for notifications
	location_sharing = models.BooleanField(default=True)
	# Simple geolocation for notifications (latitude/longitude)
	latitude = models.FloatField(blank=True, null=True)
	longitude = models.FloatField(blank=True, null=True)
	created_at = models.DateTimeField(auto_now_add=True)

	def __str__(self):
		return f"{self.user.username} ({self.role})"


class Product(models.Model):
	donor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='products')
	title = models.CharField(max_length=200)
	description = models.TextField(blank=True)
	category = models.CharField(max_length=100, blank=True)
	quantity = models.FloatField(help_text='Quantity in kg or units (see unit)')
	unit = models.CharField(max_length=20, default='kg')
	photo = models.ImageField(upload_to='products/', blank=True, null=True)
	expires_at = models.DateTimeField(blank=True, null=True)
	created_at = models.DateTimeField(auto_now_add=True)
	is_available = models.BooleanField(default=True)

	def __str__(self):
		return f"{self.title} — {self.donor.username} ({self.quantity}{self.unit})"


class Reservation(models.Model):
	STATUS_CHOICES = (
		('pending', 'Pending'),
		('reserved', 'Reserved'),
		('picked_up', 'Picked up'),
		('cancelled', 'Cancelled'),
	)

	product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reservations')
	beneficiary = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reservations')
	quantity = models.FloatField(help_text='Quantity reserved (same unit as product)')
	status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
	reserved_at = models.DateTimeField(auto_now_add=True)
	pickup_validated_at = models.DateTimeField(blank=True, null=True)
	qr_token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
	qr_used = models.BooleanField(default=False)

	def __str__(self):
		return f"Reservation {self.id} - {self.product.title} by {self.beneficiary.username} ({self.status})"


class Notification(models.Model):
	user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
	message = models.TextField()
	created_at = models.DateTimeField(auto_now_add=True)
	is_read = models.BooleanField(default=False)

	def __str__(self):
		return f"Notification to {self.user.username}: {self.message[:40]}"


class DonationRecord(models.Model):
	"""Record representing a completed donation/rescue (after pickup)."""
	reservation = models.OneToOneField(Reservation, on_delete=models.CASCADE, related_name='donation_record')
	recorded_at = models.DateTimeField(auto_now_add=True)
	weight_saved = models.FloatField(help_text='Quantity saved (kg or units)')

	def __str__(self):
		return f"DonationRecord for reservation {self.reservation.id} - {self.weight_saved}"


# Signals: create Profile automatically
@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
	if created:
		Profile.objects.create(user=instance)

@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
	if hasattr(instance, 'profile'):
		instance.profile.save()


class Conversation(models.Model):
	"""A chat conversation between a user and the assistant.

	conversation can be linked to a User or left anonymous (user optional).
	"""
	user = models.ForeignKey(User, on_delete=models.SET_NULL, related_name='conversations', blank=True, null=True)
	title = models.CharField(max_length=200, blank=True, null=True)
	language = models.CharField(max_length=8, blank=True, null=True)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	def __str__(self):
		owner = self.user.username if self.user else 'anonymous'
		return f"Conversation {self.id} ({owner})"


class ChatMessage(models.Model):
	SENDER_CHOICES = (
		('user', 'User'),
		('bot', 'Bot'),
		('system', 'System'),
	)
	conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
	sender = models.CharField(max_length=16, choices=SENDER_CHOICES, default='user')
	text = models.TextField()
	language = models.CharField(max_length=8, blank=True, null=True)
	provider = models.CharField(max_length=64, blank=True, null=True, help_text='Which service generated the response')
	provider_response = models.JSONField(blank=True, null=True, help_text='Raw provider response (if any)')
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ('created_at',)

	def __str__(self):
		return f"{self.sender}: {self.text[:40]}"

