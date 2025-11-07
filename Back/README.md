# FoodSaver — Backend (Django)

Ce dépôt contient le backend Django du projet FoodSaver (MVP). Il expose une API REST utilisée par une application Flutter. L'authentification se fait via JWT (djangorestframework-simplejwt).

Ce qui est implémenté et vérifié
- Comptes multi-rôles : `donor` (donateur), `beneficiary` (bénéficiaire) et `admin` via le modèle `Profile`.
- CRUD des produits (don) avec support d'image (upload de médias).
- Réservations par les bénéficiaires : création d'une réservation et génération d'un QR (image PNG encodée en base64, retournée en `qr_image`).
- Validation au point de retrait : endpoint de validation par token QR (`/api/qr/validate/`) qui marque la réservation et crée un enregistrement de don.
- Endpoints d'impact (quantités sauvegardées personnelles et globales).
- Authentification JWT.
- Notifications (modèle et endpoint), enregistrement du `push_token` et endpoint de notification géolocalisée.
- Chatbot et conversations : utilisation optionnelle d'OpenAI (si `OPENAI_API_KEY` configuré), sinon fallback local.

Prérequis et installation (PowerShell)

1) Récupérer le code et créer un environnement virtuel

```powershell
cd "e:/GitHub/Food Saver/Back"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

2) Variables d'environnement et `.env`

Le projet lit un fichier `.env` à la racine si présent (chargé automatiquement). Vous pouvez y définir :

- `OPENAI_API_KEY` — clé OpenAI (optionnel). Si présente et active, le chatbot utilisera OpenAI. En cas d'erreur (quota, clé invalide), le service retombera automatiquement sur la réponse locale.
- `FIREBASE_CREDENTIALS` — chemin vers le fichier JSON du compte de service Firebase pour envoyer des FCM.

Exemple `.env` (ne pas committer) :

```
OPENAI_API_KEY=sk-...
FIREBASE_CREDENTIALS=C:/path/to/firebase-service-account.json
```

3) Migrations et superutilisateur

```powershell
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
```

4) Démarrer le serveur de développement

```powershell
python manage.py runserver
```

Point d'entrée dans le navigateur

Visitez `http://127.0.0.1:8000/` — il redirige maintenant vers l'interface Swagger UI (`/api/docs/`) pour explorer l'API.

Endpoints principaux (base `/api/`)
- `auth/register/` POST — inscription (username, email, password, role optionnel via `role`).
- `auth/token/` POST — obtenir tokens JWT (username + password).
- `auth/token/refresh/` POST — rafraîchir le token.
- `products/` — CRUD produits (les donateurs peuvent créer des produits).
- `reservations/` — création de réservation (bénéficiaires). Réponse inclut `qr_image` (data URI) et `qr_token`.
- `qr/validate/` POST — validation du pickup : `{ "reservation_id": <id>, "token": "<qr_token>" }`.
- `impact/` GET — totaux personnels et globaux sauvegardés.

Endpoints additionnels
- `device/register/` POST — enregistrer `push_token` du terminal : `{ "push_token": "...", "platform": "android" }`.
- `notifications/` GET — lister les notifications de l'utilisateur.
- `notify/geo/` POST — envoyer une notification aux utilisateurs opt-in autour d'une position : `{ "latitude": <float>, "longitude": <float>, "radius_km": <float>, "message": "..." }`.
- `profile/location/` POST — mettre à jour la position de l'utilisateur (latitude/longitude).
- `profile/` GET/PATCH — récupérer / modifier le profil courant (PATCH renvoie le profil mis à jour).
- `profile/location-sharing/` POST — activer/désactiver le partage de position : `{ "enabled": true }`.
- `chat/` POST — envoyer un message au chatbot : `{ "conversation_id"?: int, "message": "...", "language"?: "fr" }`.
- `chat/conversations/` GET — lister les conversations de l'utilisateur (auth requis).
- `chat/conversations/<id>/` GET — récupérer une conversation et ses messages (auth requis).

Utilisation avec Flutter (exemples rapides)

1) Inscription (exemple avec la package `http`)

```dart
final resp = await http.post(Uri.parse('http://10.0.2.2:8000/api/auth/register/'),
  headers: {'Content-Type': 'application/json'},
  body: jsonEncode({
    'username': 'alice',
    'email': 'alice@example.com',
    'password': 'secret123',
    'role': 'beneficiary'
  }),
);
```

2) Obtenir un token JWT

```dart
final resp = await http.post(Uri.parse('http://10.0.2.2:8000/api/auth/token/'),
  headers: {'Content-Type': 'application/json'},
  body: jsonEncode({'username': 'alice', 'password': 'secret123'}),
);
final body = jsonDecode(resp.body);
final access = body['access'];
// Utiliser Authorization: Bearer <access>
```

3) Réserver un produit

```dart
final headers = {'Authorization': 'Bearer $access', 'Content-Type': 'application/json'};
final res = await http.post(
  Uri.parse('http://10.0.2.2:8000/api/reservations/'),
  headers: headers,
  body: jsonEncode({'product': 1, 'quantity': 2.0}),
);
final reservation = jsonDecode(res.body);
final qrDataUri = reservation['qr_image'];
// qrDataUri = "data:image/png;base64,..." -> afficher avec Image.memory(base64Decode(...))
```

Validation du QR (au pickup)

```dart
final validate = await http.post(
  Uri.parse('http://10.0.2.2:8000/api/qr/validate/'),
  headers: headers,
  body: jsonEncode({'reservation_id': reservation['id'], 'token': reservation['qr_token']}),
);
```

OpenAPI / génération client

- Schéma OpenAPI disponible à `/api/schema/` et Swagger UI à `/api/docs/`.
- Pour générer un client Dart/Flutter utilisez `openapi-generator-cli` (ou le CLI de votre choix) en téléchargeant d'abord `/api/schema/`.

Authentification dans Swagger UI

- Allez sur `/api/docs/`, cliquez sur "Authorize" et collez `Bearer <access_token>` obtenu via `/api/auth/token/`.

Comportement du chatbot et OpenAI

- Si `OPENAI_API_KEY` est configuré et valide, le backend tentera d'utiliser OpenAI (modèle configurable via `OPENAI_MODEL`).
- Si l'appel à OpenAI échoue (par ex. quota épuisé) ou si la clé est absente, le backend bascule automatiquement sur un répondeur local et le service reste opérationnel.

Tests

- Une suite de tests API couvre les flux principaux (auth, produits, réservations/QR, profil, notifications, chat).
- Pour lancer les tests :

```powershell
python manage.py test FoodSaver.tests_api -v 2
```

Notes de sécurité et production

- Ne commitez jamais `.env` ni les clés privées (service accounts). Utilisez un gestionnaire de secrets pour la prod.
- Configurez `ALLOWED_HOSTS`, `DEBUG=False`, SSL, stockage d'objets pour les médias et des règles de throttling appropriées en production.

Support & améliorations possibles

- Intégration complète APNs pour iOS (actuellement esquissée).
- Tests d'intégration pour les notifications FCM réelles (nécessite `FIREBASE_CREDENTIALS`).
- CI (GitHub Actions) pour lancer les tests et la validation à chaque PR.

Si vous voulez, je peux :
- appliquer les migrations locales et créer un superuser,
- installer `openai` et `python-dotenv` et tester le chemin OpenAI si vous fournissez une clé active,
- ajouter un workflow CI minimal pour exécuter la suite de tests.

---

README mis à jour en français et vérifié par rapport au code actuel (endpoints, variables d'environnement, comportement OpenAI/FCM, redirection racine vers `/api/docs/`).
