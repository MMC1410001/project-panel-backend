import os
import json
import firebase_admin
from firebase_admin import credentials, auth
from dotenv import load_dotenv
import logging

load_dotenv()

logger = logging.getLogger(__name__)

# Initialize Firebase Admin SDK
_firebase_app = None

def initialize_firebase():
    """Initialize Firebase Admin SDK"""
    global _firebase_app
    
    if _firebase_app is not None:
        return _firebase_app
    
    try:
        # Try to load from service.json file first
        service_json_path = os.path.join(os.path.dirname(__file__), "service.json")
        
        if os.path.exists(service_json_path):
            # Use service.json file
            with open(service_json_path, 'r') as f:
                service_account_info = json.load(f)
            cred = credentials.Certificate(service_account_info)
            _firebase_app = firebase_admin.initialize_app(cred)
            logger.info("Firebase Admin SDK initialized with service.json file")
        else:
            # Fallback to environment variables
            project_id = os.getenv("FIREBASE_PROJECT_ID")
            private_key = os.getenv("FIREBASE_PRIVATE_KEY")
            client_email = os.getenv("FIREBASE_CLIENT_EMAIL")
            
            if project_id and private_key and client_email:
                # Use service account credentials from environment
                cred = credentials.Certificate({
                    "type": "service_account",
                    "project_id": project_id,
                    "private_key": private_key.replace("\\n", "\n"),
                    "client_email": client_email,
                    "token_uri": "https://oauth2.googleapis.com/token",
                })
                _firebase_app = firebase_admin.initialize_app(cred)
                logger.info("Firebase Admin SDK initialized with service account credentials from .env")
            else:
                # Try to use default credentials (for local development with gcloud)
                _firebase_app = firebase_admin.initialize_app()
                logger.info("Firebase Admin SDK initialized with default credentials")
    except Exception as e:
        logger.error(f"Failed to initialize Firebase Admin SDK: {str(e)}")
        raise
    
    return _firebase_app


def verify_firebase_token(token: str) -> dict:
    """
    Verify Firebase ID token and return decoded token
    
    Args:
        token: Firebase ID token string
        
    Returns:
        Decoded token dictionary with user info
        
    Raises:
        ValueError: If token is invalid
    """
    try:
        if _firebase_app is None:
            initialize_firebase()
        
        decoded_token = auth.verify_id_token(token)
        return decoded_token
    except Exception as e:
        logger.error(f"Token verification failed: {str(e)}")
        raise ValueError(f"Invalid token: {str(e)}")


def get_user_from_token(token: str) -> dict:
    """
    Get user information from Firebase token
    
    Args:
        token: Firebase ID token string
        
    Returns:
        Dictionary with user_id, email, name, and photo_url
    """
    decoded_token = verify_firebase_token(token)
    
    # Get user record from Firebase to get name and photo
    user_id = decoded_token.get("uid")
    name = None
    photo_url = None
    
    try:
        if _firebase_app is None:
            initialize_firebase()
        firebase_user = auth.get_user(user_id)
        name = firebase_user.display_name
        photo_url = firebase_user.photo_url
    except Exception as e:
        logger.warning(f"Could not fetch Firebase user details for {user_id}: {str(e)}")
        # Fallback to token claims
        name = decoded_token.get("name")
        photo_url = decoded_token.get("picture")
    
    return {
        "user_id": user_id,
        "email": decoded_token.get("email", ""),
        "name": name,
        "photo_url": photo_url,
    }

