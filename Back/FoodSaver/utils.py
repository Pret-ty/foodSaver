import logging
import os
from django.conf import settings

logger = logging.getLogger(__name__)

# Try to initialize Firebase Admin if credentials are provided
_firebase_app = None
try:
    import firebase_admin
    from firebase_admin import credentials, messaging

    cred_path = getattr(settings, 'FIREBASE_CREDENTIALS', None) or os.environ.get('FIREBASE_CREDENTIALS')
    if cred_path:
        try:
            cred = credentials.Certificate(cred_path)
            _firebase_app = firebase_admin.initialize_app(cred)
            logger.info('Firebase Admin initialized')
        except Exception as e:
            logger.warning(f'Failed to initialize Firebase Admin: {e}')
    else:
        logger.info('No FIREBASE_CREDENTIALS configured; FCM disabled')
except Exception as e:
    firebase_admin = None
    messaging = None
    logger.info('firebase_admin package not available: %s', e)


def send_push(user, message, title=None, data=None):
    """Send push notifications using FCM when available.

    - `user` is a Django User instance; function looks for `user.profile.push_token`.
    - `message` is the notification body.
    - `title` and `data` are optional.

    Returns True if delivered (or simulated), False otherwise.
    """
    token = getattr(getattr(user, 'profile', None), 'push_token', None)
    if not token:
        logger.info(f'No push token for user {user.id} - skipping push')
        return False

    # If firebase_admin.messaging is available and app initialized, use it
    if messaging and _firebase_app is not None:
        try:
            message_obj = messaging.Message(
                notification=messaging.Notification(title=title or 'FoodSaver', body=message),
                token=token,
                data=data or {},
            )
            resp = messaging.send(message_obj)
            logger.info(f'FCM message sent to user {user.id}: {resp}')
            return True
        except Exception as e:
            logger.warning(f'FCM send failed for user {user.id}: {e}')
            return False

    # APNs integration could be added here using apns2 if configured (left as TODO)

    # Fallback: log as simulated delivery
    logger.info(f'Simulated push to user {user.id} (token={token}): {message}')
    return True


def generate_chat_response(user, text, language=None, conversation=None):
    """Generate a chat assistant response.

    Behavior:
    - If OPENAI_API_KEY (or other provider) configured, attempt to use it (simple optional integration).
    - Otherwise, fall back to a small rule-based responder with basic multilingual templates.

    Returns: (reply_text, provider_name, provider_raw_response)
    """
    # Prefer external provider if configured (OpenAI). Otherwise fall back to local rules.
    txt = (text or '').strip()
    lang = (language or 'fr').lower()

    # Try OpenAI if API key present
    api_key = getattr(settings, 'OPENAI_API_KEY', None) or os.environ.get('OPENAI_API_KEY')
    if api_key:
        try:
            import openai
            openai.api_key = api_key
            # craft a short system prompt tuned to the FoodSaver assistant and the requested language
            if lang.startswith('fr'):
                system_prompt = (
                    "Vous êtes l'assistant FoodSaver. Répondez en français de façon concise et utile. Aidez l'utilisateur à trouver des invendus, réserver, gérer le profil, et expliquer les étapes."
                )
            else:
                system_prompt = (
                    "You are the FoodSaver assistant. Reply concisely and helpfully in the requested language. Help users find donations, reserve items, manage profiles, and explain steps."
                )

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": txt},
            ]

            # Adjust model choice if provided in settings
            model = getattr(settings, 'OPENAI_MODEL', 'gpt-3.5-turbo')
            resp = openai.ChatCompletion.create(
                model=model,
                messages=messages,
                max_tokens=256,
                temperature=getattr(settings, 'OPENAI_TEMPERATURE', 0.2),
            )

            # extract reply
            choice = resp.get('choices', [])[0]
            reply = ''
            if choice and 'message' in choice:
                reply = choice['message'].get('content', '').strip()
            if not reply:
                # fallback to short local reply if provider returned nothing
                raise Exception('Empty reply from OpenAI')
            return (reply, 'openai', resp)
        except Exception as e:
            # Capture provider error details for logging and diagnostics. We
            # will fall back to the local responder but include the error info
            # in the provider_raw_response so callers/tests can detect the
            # provider failure if needed.
            err_info = {'error': str(e), 'type': e.__class__.__name__}
            logger.warning('OpenAI provider failed or not available: %s; falling back to local responder', err_info)
            # keep going to the local fallback below and return err_info as
            # the provider_raw_response
            provider_error_info = err_info

    # Simple rule-based replies (fallback)
    ltxt = txt.lower()
    # greetings
    if any(g in ltxt for g in ('hello', 'hi', 'bonjour', 'salut')):
        if lang.startswith('fr'):
            return ("Bonjour ! Je peux vous aider à trouver des invendus, réserver, ou gérer votre profil.", 'local', None)
        return ("Hello! I can help you find donations, make reservations, or manage your profile.", 'local', None)

    # help intent
    if 'help' in ltxt or 'aide' in ltxt or 'comment' in ltxt:
        if lang.startswith('fr'):
            return ("Je peux vous guider: créez un compte, publiez un produit, ou réservez un don. Que voulez-vous faire ?", 'local', None)
        return ("I can guide you: create an account, post a product, or reserve a donation. What would you like to do?", 'local', None)

    # reserve intent
    if any(k in ltxt for k in ('réserv', 'reserve', 'je veux', 'prendre')):
        if lang.startswith('fr'):
            return ("Pour réserver, trouvez un produit et utilisez le bouton 'Réserver' avec la quantité souhaitée.", 'local', None)
        return ("To reserve, find a product and use the 'Reserve' button with the quantity you want.", 'local', None)

    # fallback short reply
    if lang.startswith('fr'):
        return ("Désolé, je n'ai pas compris — pouvez-vous préciser ?", 'local', provider_error_info if 'provider_error_info' in locals() else None)
    return ("Sorry, I didn't understand — can you clarify?", 'local', provider_error_info if 'provider_error_info' in locals() else None)

