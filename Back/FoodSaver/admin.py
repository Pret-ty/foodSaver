from django.contrib import admin
from .models import Profile, Product, Reservation, Notification, DonationRecord
from .models import Conversation, ChatMessage


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
	list_display = ('user', 'role', 'phone', 'created_at')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
	list_display = ('title', 'donor', 'quantity', 'unit', 'is_available', 'created_at')
	search_fields = ('title', 'donor__username')


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
	list_display = ('id', 'product', 'beneficiary', 'quantity', 'status', 'reserved_at')
	list_filter = ('status',)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
	list_display = ('user', 'message', 'created_at', 'is_read')


@admin.register(DonationRecord)
class DonationRecordAdmin(admin.ModelAdmin):
	list_display = ('reservation', 'weight_saved', 'recorded_at')


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
	list_display = ('id', 'user', 'title', 'language', 'created_at')
	search_fields = ('title', 'user__username')


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
	list_display = ('conversation', 'sender', 'text', 'created_at')
	list_filter = ('sender',)

