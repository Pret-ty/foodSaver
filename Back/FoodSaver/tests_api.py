from django.urls import reverse
from rest_framework.test import APITestCase
from django.utils import timezone
from datetime import timedelta
from django.test import override_settings
from rest_framework import status
from django.contrib.auth.models import User
from FoodSaver.models import Product, Reservation, Notification, Conversation, ChatMessage
import base64
import time


class FullAPITest(APITestCase):
    def setUp(self):
        # Throttles are disabled for tests via @override_settings on the class

        # Register donor and beneficiary via API
        self.register_url = '/api/auth/register/'
        self.token_url = '/api/auth/token/'
        # create donor
        r = self.client.post(self.register_url, {
            'username': 'donor1',
            'email': 'donor1@example.com',
            'password': 'donorpass',
            'role': 'donor'
        }, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        # create beneficiary
        r = self.client.post(self.register_url, {
            'username': 'benef1',
            'email': 'benef1@example.com',
            'password': 'benefpass',
            'role': 'beneficiary'
        }, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)

        # obtain tokens
        r = self.client.post(self.token_url, {'username': 'donor1', 'password': 'donorpass'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.donor_token = r.data['access']
        r = self.client.post(self.token_url, {'username': 'benef1', 'password': 'benefpass'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.benef_token = r.data['access']

        # create product as donor
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/products/', {
            'title': 'Bread surplus',
            'description': 'Leftover baguettes',
            'quantity': 10.0,
            'unit': 'kg'
        }, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        self.product = r.data

    def test_edge_cases(self):
        # create an expired product directly via ORM
        donor_user = User.objects.get(username='donor1')
        expired = Product.objects.create(donor=donor_user, title='Expired milk', description='Old', quantity=1.0, unit='kg', expires_at=timezone.now() - timedelta(days=1))

        # beneficiary tries to reserve more than available
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.post('/api/reservations/', {'product': self.product['id'], 'quantity': 999.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

        # beneficiary tries to reserve expired product
        r = self.client.post('/api/reservations/', {'product': expired.id, 'quantity': 1.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

        # create valid reservation and attempt invalid QR token
        r = self.client.post('/api/reservations/', {'product': self.product['id'], 'quantity': 1.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        reservation_id = r.data['id']

        # donor attempts to validate with wrong token
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/qr/validate/', {'reservation_id': reservation_id, 'token': '00000000-0000-0000-0000-000000000000'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

    def test_permission_boundaries(self):
        # donor should not be allowed to create reservations
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/reservations/', {'product': self.product['id'], 'quantity': 1.0}, format='json')
        self.assertIn(r.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_401_UNAUTHORIZED))

        # beneficiary should not be allowed to create products
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.post('/api/products/', {
            'title': 'Not allowed', 'description': 'Should fail', 'quantity': 1.0, 'unit': 'kg'
        }, format='json')
        self.assertIn(r.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_401_UNAUTHORIZED))

    def test_reservation_and_qr_flow(self):
        # beneficiary creates reservation
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.post('/api/reservations/', {'product': self.product['id'], 'quantity': 2.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        self.assertIn('qr_image', r.data)
        self.assertIn('qr_token', r.data)
        reservation_id = r.data['id']
        qr_token = r.data['qr_token']

        # donor validates pickup
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/qr/validate/', {'reservation_id': reservation_id, 'token': qr_token}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data['detail'], 'Pickup validated')

        # check product quantity decreased
        r = self.client.get(f"/api/products/{self.product['id']}/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        # product quantity should be 8.0 now
        self.assertAlmostEqual(r.data['quantity'], 8.0)

        # impact endpoint
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.get('/api/impact/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('personal_saved', r.data)

    def test_profile_and_location_and_notifications_and_chat(self):
        # beneficiary: get profile
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.get('/api/profile/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('user', r.data)

        # patch phone
        r = self.client.patch('/api/profile/', {'phone': '+22990000000'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('user', r.data)
        # update location
        r = self.client.post('/api/profile/location/', {'latitude': 6.37, 'longitude': 2.39}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)

        # register device token
        r = self.client.post('/api/device/register/', {'push_token': 'fake_token_123', 'platform': 'android'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)

        # donor sends geo notify (near beneficiary)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/notify/geo/', {'latitude': 6.37, 'longitude': 2.39, 'radius_km': 10, 'message': 'Test near you'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('notified', r.data)

        # beneficiary checks notifications
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.get('/api/notifications/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        # should have at least one notification
        self.assertTrue(len(r.data) >= 1)

        # chat endpoint
        r = self.client.post('/api/chat/', {'message': 'Bonjour, aide', 'language': 'fr'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('conversation_id', r.data)
        conv_id = r.data['conversation_id']
        self.assertIn('reply', r.data)

        # conversation list
        r = self.client.get('/api/chat/conversations/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(any(c['id'] == conv_id for c in r.data))

        # conversation detail
        r = self.client.get(f'/api/chat/conversations/{conv_id}/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn('messages', r.data)
        self.assertTrue(len(r.data['messages']) >= 2)

    def test_qr_reuse_and_unavailable_product(self):
        # beneficiary creates a reservation
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.post('/api/reservations/', {'product': self.product['id'], 'quantity': 1.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        reservation_id = r.data['id']
        qr_token = r.data['qr_token']

        # donor validates pickup successfully
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.donor_token}')
        r = self.client.post('/api/qr/validate/', {'reservation_id': reservation_id, 'token': qr_token}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)

        # donor tries to validate again -> QR already used
        r = self.client.post('/api/qr/validate/', {'reservation_id': reservation_id, 'token': qr_token}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

        # create a product marked not available and attempt reservation
        donor_user = User.objects.get(username='donor1')
        not_avail = Product.objects.create(donor=donor_user, title='Gone', description='Nope', quantity=0.0, unit='kg', is_available=False)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.post('/api/reservations/', {'product': not_avail.id, 'quantity': 1.0}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

    def test_anonymous_chat_and_conversation_access(self):
        # anonymous chat creates a conversation with no user
        self.client.credentials()  # logout
        r = self.client.post('/api/chat/', {'message': 'Hello anonymous', 'language': 'en'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        conv_id = r.data['conversation_id']

        # auth user should not see anonymous conversation in their list
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.benef_token}')
        r = self.client.get('/api/chat/conversations/')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertFalse(any(c['id'] == conv_id for c in r.data))

        # trying to GET conversation detail for anonymous conv as auth user should be forbidden
        r = self.client.get(f'/api/chat/conversations/{conv_id}/')
        self.assertIn(r.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))


# End of tests
